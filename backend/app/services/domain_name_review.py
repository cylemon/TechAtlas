"""Read-only AI review for proposed seed-domain names.

The deterministic checks mirror the PATCH /domains validation so the edit
dialog can show blocking errors before saving. The LLM review is advisory
and never writes to the database.
"""

from __future__ import annotations

import asyncio
import json
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import Entity, SeedDomain
from app.errors import AppError, NotFoundError, ValidationError
from app.normalization import normalize_name
from app.providers.router import ProviderRouter
from app.services.candidates import validate_candidate_name
from app.services.domains import ensure_domain_name_available
from app.services.execution_runs import track_execution_unit
from app.workflows.structured import generate_structured

_REVIEW_TIMEOUT_SEC = 20.0
_OTHER_DOMAIN_LIMIT = 50
_DESCRIPTION_CLIP = 200


class DomainNameReviewAssessment(BaseModel):
    verdict: Literal[
        "SUITABLE", "NEEDS_ADJUSTMENT", "UNSUITABLE"
    ]
    fit: Literal[
        "GOOD", "TOO_BROAD", "TOO_NARROW", "OFF_SCOPE", "UNCLEAR"
    ]
    overlap_notes: str = Field(default="", max_length=1000)
    marketing_risk: str = Field(default="", max_length=500)
    suggestions: list[str] = Field(default_factory=list)
    summary: str = Field(default="", max_length=800)


def _json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if str(item).strip()]


def _clip(value: str | None, limit: int = _DESCRIPTION_CLIP) -> str:
    compact = " ".join((value or "").split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 1].rstrip()}…"


def _domain_key(name: str) -> str:
    key = normalize_name(name)
    return key or " ".join(name.split()).casefold()


class DomainNameReviewService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider_router: ProviderRouter,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._provider_router = provider_router
        self._settings = settings

    async def review(self, domain_id: str, name: str) -> dict:
        proposed = " ".join(name.split()).strip()
        if not proposed:
            raise ValidationError("领域名称不能为空。")

        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise NotFoundError("领域不存在或已被删除。")
            deterministic = await self._deterministic_check(
                session, domain, proposed
            )
            if not deterministic["valid"]:
                return {
                    "verdict": "UNSUITABLE",
                    "changed": proposed != domain.name,
                    "deterministic": deterministic,
                    "assessment": None,
                    "summary": (
                        deterministic["errors"][0]
                        if deterministic["errors"]
                        else "该领域名称不可用。"
                    ),
                    "degraded": False,
                }
            if proposed == domain.name:
                return {
                    "verdict": "SUITABLE",
                    "changed": False,
                    "deterministic": deterministic,
                    "assessment": None,
                    "summary": "名称未变化，无需评审。",
                    "degraded": False,
                }
            context = await self._build_context(
                session, domain, proposed
            )

        async with track_execution_unit(
            "domain_name_review",
            trigger_source="API",
            run_ref_type="DOMAIN",
            run_ref_id=domain_id,
        ) as run:
            try:
                assessment = await asyncio.wait_for(
                    generate_structured(
                        self._provider_router,
                        messages=[
                            {
                                "role": "system",
                                "content": self._system_prompt(),
                            },
                            {
                                "role": "user",
                                "content": context,
                            },
                        ],
                        schema=DomainNameReviewAssessment,
                        temperature=0.1,
                        selection=None,
                    ),
                    timeout=min(
                        _REVIEW_TIMEOUT_SEC,
                        max(5.0, self._settings.llm_timeout_sec),
                    ),
                )
            except Exception:  # noqa: BLE001 - review degrades, never blocks
                run.mark_degraded("名称 AI 评审降级。")
                return {
                    "verdict": "NEEDS_ADJUSTMENT",
                    "changed": True,
                    "deterministic": deterministic,
                    "assessment": None,
                    "summary": (
                        "AI 评审暂不可用，仅完成名称格式与唯一性校验。"
                    ),
                    "degraded": True,
                }

            return {
                "verdict": assessment.verdict,
                "changed": True,
                "deterministic": deterministic,
                "assessment": assessment.model_dump(mode="json"),
                "summary": assessment.summary
                or "AI 评审已完成，请结合建议判断。",
                "degraded": False,
            }

    async def _deterministic_check(
        self,
        session: AsyncSession,
        domain: SeedDomain,
        proposed: str,
    ) -> dict:
        errors = list(validate_candidate_name(proposed))
        conflicts: list[dict] = []
        if not errors:
            key = _domain_key(proposed)
            try:
                await ensure_domain_name_available(
                    session, proposed, exclude_id=domain.id
                )
            except AppError as exc:
                errors.append(exc.message)
                rows = (
                    await session.execute(
                        select(SeedDomain.id, SeedDomain.name).where(
                            SeedDomain.normalized_name == key,
                            SeedDomain.id != domain.id,
                        )
                    )
                ).all()
                conflicts.extend(
                    {
                        "domain_id": row[0],
                        "domain_name": row[1],
                        "match_type": "NAME",
                    }
                    for row in rows
                )

            collision = await session.scalar(
                select(Entity.id).where(
                    Entity.domain_id == domain.id,
                    Entity.normalized_name == key,
                    Entity.is_root.is_(False),
                )
            )
            if collision is not None:
                errors.append(
                    "同领域已存在同名实体，无法使用该领域名称。"
                )

        return {
            "valid": not errors,
            "unique": not conflicts,
            "errors": errors,
            "conflicts": conflicts,
        }

    async def _build_context(
        self,
        session: AsyncSession,
        domain: SeedDomain,
        proposed: str,
    ) -> str:
        other_domains = (
            (
                await session.execute(
                    select(SeedDomain)
                    .where(SeedDomain.id != domain.id)
                    .order_by(SeedDomain.name)
                    .limit(_OTHER_DOMAIN_LIMIT)
                )
            )
            .scalars()
            .all()
        )
        lines = [
            f"目标领域 ID：{domain.id}",
            f"当前名称：{domain.name}",
            f"拟用新名称：{proposed}",
            f"当前描述：{_clip(domain.description) or '（空）'}",
            "当前关键词："
            + ("、".join(_json_list(domain.keywords_json)) or "（空）"),
            "包含范围："
            + (
                "、".join(_json_list(domain.scope_includes_json))
                or "（空）"
            ),
            "排除范围："
            + (
                "、".join(_json_list(domain.scope_excludes_json))
                or "（空）"
            ),
            "",
            "其它领域（用于判断语义重叠）：",
        ]
        for item in other_domains:
            lines.append(
                f"- {item.name}：{_clip(item.description) or '（无描述）'}"
            )
        return "\n".join(lines)

    @staticmethod
    def _system_prompt() -> str:
        return (
            "你是 TechAtlas 的名称 AI 评审执行单元。判断拟用新名称是否适合"
            "作为该技术领域的正式名称。评审维度：\n"
            "1. 是否贴合领域描述、包含/排除范围与关键词；\n"
            "2. 是否与其它领域语义重叠；\n"
            "3. 是否过宽、过窄或偏离领域范围；\n"
            "4. 是否有营销化、版本号、缩写歧义或不易理解的问题。\n"
            "只输出符合以下 JSON Schema 的 JSON，不要输出 Markdown、"
            "解释或额外文本：\n"
            "{\n"
            '  "verdict": "SUITABLE | NEEDS_ADJUSTMENT | UNSUITABLE",\n'
            '  "fit": "GOOD | TOO_BROAD | TOO_NARROW | OFF_SCOPE | UNCLEAR",\n'
            '  "overlap_notes": "与其它领域的重叠说明，可为空",\n'
            '  "marketing_risk": "营销化风险说明，可为空",\n'
            '  "suggestions": ["1-3 个替代名称建议"],\n'
            '  "summary": "一句话结论"\n'
            "}\n"
            "这是建议不是裁决：用户仍可以保存名称。"
        )
