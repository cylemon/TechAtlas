from __future__ import annotations

import json
import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.capabilities.base import (
    Capability,
    CapabilityContext,
    CapabilitySpec,
)
from app.db.base import utcnow
from app.db.models import (
    AtlasAction,
    AtlasSession,
    BackgroundJob,
    Entity,
    Relation,
    SeedDomain,
)
from app.errors import ValidationError
from app.services.action_resolution import resolve_domain_reference
from app.services.background_jobs import BackgroundJobService
from app.workflows.domain_enrichment import (
    DomainEnrichmentOutput,
    DomainEnrichmentService,
)


def _action_id() -> str:
    return f"act_{uuid.uuid4().hex[:12]}"


def _job_id() -> str:
    return f"job_{uuid.uuid4().hex[:12]}"


def _json_loads(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _count_text(
    entity_count: int | None, relation_count: int | None
) -> str:
    if entity_count is None and relation_count is None:
        return "新增数量由系统根据领域规模决定"
    parts = []
    if entity_count is not None:
        parts.append(f"{entity_count} 个节点")
    if relation_count is not None:
        parts.append(f"{relation_count} 条关系")
    return "、".join(parts)


class ProposeDomainEnrichmentInput(BaseModel):
    domain_id: str | None = Field(
        None,
        min_length=1,
        description=(
            "目标领域 ID；已知时填写。省略时使用当前领域，"
            "或通过 domain_name 解析。"
        ),
    )
    domain_name: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description=(
            "目标领域名称或别名；仅在无法使用当前领域时填写。"
        ),
    )
    target_entity_count: int | None = Field(
        None,
        ge=0,
        le=50,
        description="目标新增推断节点数；省略时由系统决定。",
    )
    target_relation_count: int | None = Field(
        None,
        ge=0,
        le=100,
        description="目标新增推断关系数；省略时由系统决定。",
    )
    user_instruction: str | None = Field(
        None,
        max_length=1000,
        description="用户的补充要求，例如重点关注的方向。",
    )

    @field_validator("domain_id", "domain_name")
    @classmethod
    def _strip_domain_ref(
        cls, value: str | None
    ) -> str | None:
        if value is None:
            return None
        stripped = " ".join(value.split()).strip()
        return stripped or None


class ProposeDomainEnrichmentCapability(Capability):
    spec = CapabilitySpec(
        name="propose_domain_enrichment",
        description=(
            "当用户要求扩充某个技术领域的知识节点/关系、且没有提供外部来源时，"
            "生成等待用户确认的 DOMAIN_ENRICHMENT action，并先在后台生成"
            "具体节点/关系预览。补全由 LLM 直接推断并全部标记 AI_INFERRED，"
            "不检索外部来源、不写 evidence_links、不在预览确认前写入图谱。"
            "用户明确要求‘先检索来源再补全’时不要调用本工具。"
        ),
        input_model=ProposeDomainEnrichmentInput,
        triggers=frozenset({"AGENT"}),
        effect="PROPOSE",
        timeout_sec=20,
        ui_renderer="domain_enrichment",
    )

    async def run(
        self,
        ctx: CapabilityContext,
        payload: ProposeDomainEnrichmentInput,
    ) -> dict:
        if not ctx.session_id:
            raise ValueError("领域补全必须关联一个对话会话。")
        if (
            payload.target_entity_count == 0
            and payload.target_relation_count == 0
        ):
            raise ValueError("目标节点数与关系数不能同时为 0。")

        async with ctx.session_factory() as session:
            conversation = await session.get(
                AtlasSession, ctx.session_id
            )
            if conversation is None:
                raise ValueError("会话不存在或已被删除。")
            resolution = await resolve_domain_reference(
                session,
                domain_id=payload.domain_id,
                domain_name=payload.domain_name,
                current_domain_id=ctx.domain_id,
            )
            if resolution.status != "OK" or resolution.domain is None:
                return {
                    "status": resolution.status,
                    "candidates": resolution.candidates,
                    "message": (
                        resolution.message
                        or "请指定要补全的目标领域。"
                    ),
                    "degraded": False,
                }
            domain = resolution.domain
            entity_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(Entity)
                    .where(
                        Entity.domain_id == domain.id,
                        Entity.status == "VERIFIED",
                    )
                )
                or 0
            )
            relation_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(Relation)
                    .where(
                        Relation.domain_id == domain.id,
                        Relation.status == "VERIFIED",
                        Relation.superseded_at.is_(None),
                    )
                )
                or 0
            )
            action_input = {
                "domain_id": domain.id,
                "domain_name": domain.name,
                "target_entity_count": payload.target_entity_count,
                "target_relation_count": (
                    payload.target_relation_count
                ),
                "user_instruction": (
                    payload.user_instruction.strip()
                    if payload.user_instruction
                    else None
                ),
            }
            action_id = _action_id()
            count_text = _count_text(
                payload.target_entity_count,
                payload.target_relation_count,
            )
            summary = (
                f"将为「{domain.name}」生成推断补全：{count_text}；"
                "正在生成节点/关系预览，确认后写入。"
            )
            preview_job_id = _job_id()
            result = {
                "title": "领域补全待确认",
                "summary": summary,
                "target_domain_id": domain.id,
                "target_domain_name": domain.name,
                "mode": "LLM_INFERRED",
                "mode_label": "LLM 推断",
                "write_marker": "AI_INFERRED",
                "requested_entity_count": (
                    payload.target_entity_count
                ),
                "requested_relation_count": (
                    payload.target_relation_count
                ),
                "existing_entity_count": entity_count,
                "existing_relation_count": relation_count,
                "user_instruction": action_input[
                    "user_instruction"
                ],
                "options": [],
                "preview_status": "PENDING",
                "preview_job_id": preview_job_id,
                "preview_items": None,
                "preview_error": None,
                "job_id": None,
                "job_status": None,
                "progress": None,
                "enrichment_result": None,
            }
            action = AtlasAction(
                id=action_id,
                session_id=ctx.session_id,
                action_type="DOMAIN_ENRICHMENT",
                status="AWAITING_CONFIRMATION",
                input_json=json.dumps(
                    action_input, ensure_ascii=False
                ),
                result_json=json.dumps(result, ensure_ascii=False),
                fact_check_record_id=None,
            )
            session.add(action)
            session.add(
                BackgroundJob(
                    id=preview_job_id,
                    job_type="DOMAIN_ENRICHMENT",
                    status="PENDING",
                    domain_id=domain.id,
                    trigger_source="MANUAL",
                    input_json=json.dumps(
                        {
                            "domain_id": domain.id,
                            "mode": "PREVIEW",
                            "action_id": action_id,
                            "target_entity_count": (
                                payload.target_entity_count
                            ),
                            "target_relation_count": (
                                payload.target_relation_count
                            ),
                            "user_instruction": action_input[
                                "user_instruction"
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    progress_json=json.dumps(
                        {
                            "stage": "QUEUED",
                            "percent": 0,
                            "message": "等待生成补全预览。",
                        },
                        ensure_ascii=False,
                    ),
                )
            )
            conversation.updated_at = utcnow()
            await session.commit()

        return {
            "action_id": action_id,
            "action_type": "DOMAIN_ENRICHMENT",
            "status": "AWAITING_CONFIRMATION",
            "title": "领域补全待确认",
            "summary": summary,
            "options": [],
            "preview_status": "PENDING",
            "preview_job_id": preview_job_id,
            "target_domain_id": domain.id,
            "target_domain_name": domain.name,
            "mode": "LLM_INFERRED",
            "write_marker": "AI_INFERRED",
            "requested_entity_count": payload.target_entity_count,
            "requested_relation_count": (
                payload.target_relation_count
            ),
            "degraded": False,
        }


class ExecuteDomainEnrichmentInput(BaseModel):
    action_id: str = Field(min_length=1)
    decision: Literal["CONFIRM", "CANCEL"]


class ExecuteDomainEnrichmentCapability(Capability):
    spec = CapabilitySpec(
        name="execute_domain_enrichment",
        description=(
            "用户确认领域补全后，确定性地创建 DOMAIN_ENRICHMENT "
            "background_jobs 任务；不在请求内调用模型。该能力不接受 Atlas "
            "直接调用。"
        ),
        input_model=ExecuteDomainEnrichmentInput,
        triggers=frozenset({"API"}),
        effect="WRITE_CONFIRM",
        timeout_sec=30,
        ui_renderer="domain_enrichment",
    )

    async def run(
        self,
        ctx: CapabilityContext,
        payload: ExecuteDomainEnrichmentInput,
    ) -> dict:
        async with ctx.session_factory() as session:
            action = await session.get(AtlasAction, payload.action_id)
            if action is None:
                raise ValueError("动作不存在或已随会话删除。")
            if action.action_type != "DOMAIN_ENRICHMENT":
                raise ValueError("该动作不是领域补全任务。")
            if action.status != "AWAITING_CONFIRMATION":
                return self._payload(action)

            result = _json_loads(action.result_json)
            if payload.decision == "CANCEL":
                action.status = "CANCELLED"
                result.update(
                    {
                        "decision": "CANCEL",
                        "summary": "领域补全已取消。",
                        "options": [],
                    }
                )
                action.result_json = json.dumps(
                    result, ensure_ascii=False
                )
                action.updated_at = utcnow()
                await session.commit()
                return self._payload(action)

            action_input = _json_loads(action.input_json)
            domain_id = action_input.get("domain_id")
            if not isinstance(domain_id, str) or not domain_id:
                raise ValidationError("领域补全动作缺少目标领域。")
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise ValidationError(
                    "目标领域已不存在，无法执行领域补全。"
                )

            preview_status = result.get("preview_status")
            preview_output = result.get("preview_output")
            if (
                preview_output is None
                and preview_status in {"PENDING", "RUNNING"}
            ):
                raise ValidationError(
                    "补全预览尚未生成完成，请稍后重试。"
                )
            if (
                preview_output is None
                and preview_status == "FAILED"
            ):
                raise ValidationError(
                    "补全预览生成失败，请重新发起补全。"
                )
            if isinstance(preview_output, dict):
                try:
                    output = DomainEnrichmentOutput.model_validate(
                        preview_output
                    )
                except Exception as exc:
                    raise ValidationError(
                        "补全预览已失效，请重新生成。"
                    ) from exc
                service = DomainEnrichmentService(
                    ctx.session_factory,
                    ctx.provider_router,
                    ctx.settings,
                    background_jobs=BackgroundJobService(
                        ctx.session_factory
                    ),
                )
                persisted = await service.apply_preview(
                    domain.id, action_input, output
                )
                orphan_ids = persisted.pop(
                    "_orphan_entity_ids", []
                )
                affected_ids = persisted.pop(
                    "_affected_entity_ids", []
                )
                relink_ids = sorted(
                    set(orphan_ids) | set(affected_ids)
                )
                if relink_ids:
                    session.add(
                        BackgroundJob(
                            id=_job_id(),
                            job_type="GRAPH_BRIDGE",
                            status="PENDING",
                            domain_id=domain.id,
                            trigger_source="EVENT",
                            input_json=json.dumps(
                                {
                                    "mode": "RELINK",
                                    "domain_id": domain.id,
                                    "entity_ids": relink_ids,
                                    "scope": "NEIGHBORHOOD",
                                },
                                ensure_ascii=False,
                            ),
                            progress_json=json.dumps(
                                {
                                    "stage": "QUEUED",
                                    "percent": 0,
                                    "message": (
                                        "等待复核补全后的邻域关系。"
                                    ),
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
                result.update(
                    {
                        "decision": "CONFIRM",
                        "options": [],
                        "applied": True,
                        "preview_status": "READY",
                        "summary": (
                            f"领域「{domain.name}」补全已按预览写入。"
                        ),
                        "note": (
                            "已按确认的预览写入；未新增原文证据。"
                        ),
                        "enrichment_result": persisted,
                    }
                )
                action.status = "COMPLETED"
                action.error_message = None
                action.result_json = json.dumps(
                    result, ensure_ascii=False
                )
                action.updated_at = utcnow()
                await session.commit()
                return self._payload(action)

            existing_job = await session.scalar(
                select(BackgroundJob).where(
                    BackgroundJob.action_id == action.id
                )
            )
            if existing_job is not None:
                next_status = {
                    "COMPLETED": "COMPLETED",
                    "FAILED": "FAILED",
                    "CANCELLED": "CANCELLED",
                }.get(existing_job.status, "RUNNING")
                action.status = next_status
                result.update(
                    {
                        "options": [],
                        "job_id": existing_job.id,
                        "job_status": existing_job.status,
                        "progress": _json_loads(
                            existing_job.progress_json
                        ),
                    }
                )
                if existing_job.status == "COMPLETED":
                    result["enrichment_result"] = _json_loads(
                        existing_job.result_json
                    )
                elif existing_job.status == "FAILED":
                    action.error_message = (
                        existing_job.error_message
                    )
                action.result_json = json.dumps(
                    result, ensure_ascii=False
                )
                action.updated_at = utcnow()
                await session.commit()
                return self._payload(action)

            job = BackgroundJob(
                id=_job_id(),
                job_type="DOMAIN_ENRICHMENT",
                status="PENDING",
                action_id=action.id,
                domain_id=domain.id,
                trigger_source="MANUAL",
                input_json=json.dumps(
                    action_input, ensure_ascii=False
                ),
                progress_json=json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待后台执行。",
                    },
                    ensure_ascii=False,
                ),
            )
            session.add(job)
            action.status = "RUNNING"
            result.update(
                {
                    "decision": "CONFIRM",
                    "summary": "领域补全任务已提交后台执行。",
                    "options": [],
                    "job_id": job.id,
                    "job_status": "PENDING",
                    "progress": _json_loads(job.progress_json),
                }
            )
            action.result_json = json.dumps(
                result, ensure_ascii=False
            )
            action.updated_at = utcnow()
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                action = await session.get(
                    AtlasAction, payload.action_id
                )
                if action is None:
                    raise ValueError(
                        "动作不存在或已被删除。"
                    ) from None
                return self._payload(action)
            return self._payload(action)

    @staticmethod
    def _payload(action: AtlasAction) -> dict:
        result = _json_loads(action.result_json)
        return {
            "action_id": action.id,
            "action_type": action.action_type,
            "status": action.status,
            "options": (
                result.get("options", [])
                if action.status == "AWAITING_CONFIRMATION"
                else []
            ),
            "job_id": result.get("job_id"),
            "job_status": result.get("job_status"),
            "progress": result.get("progress"),
            "result": result,
            "error_message": action.error_message,
        }
