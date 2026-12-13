from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    DataSource,
    ProposalJudgment,
    SeedDomain,
)
from app.errors import ConflictError, NotFoundError
from app.ingestion.base import (
    AdapterNotAvailable,
    InvalidAdapterConfig,
)
from app.ingestion.registry import validate_source
from app.services.candidates import (
    CANDIDATE_NOT_READY,
    CandidateService,
    candidate_key,
    json_dict,
    json_list,
)
from app.services.domain_colors import pick_available_domain_color
from app.services.domains import (
    DOMAIN_NAME_EXISTS,
    _root_entity,
    ensure_domain_name_available,
    is_domain_name_conflict,
)
from app.services.source_registry import (
    bind_domain_source,
    ensure_source,
    recompute_onboarding_status,
    suggestion_key,
)
from app.services.source_rejections import (
    copy_candidate_rejections,
)

logger = logging.getLogger("techatlas.domain_provisioning")

CANDIDATE_NOT_FOUND = 40406
CANDIDATE_ALREADY_PROMOTED = 40908
AUTO_SOURCE_ADAPTERS = {
    "ARXIV",
    "SEMANTIC_SCHOLAR",
    "RSS_ATOM",
    "GITHUB_TOPIC",
}


def _new_domain_id() -> str:
    return f"dom_{uuid.uuid4().hex[:12]}"


def _creation_source(origins_json: str | None) -> str:
    origins = json_list(origins_json)
    # LANDSCAPE is kept only so candidates created before the landscape
    # review feature was removed still promote with their original source.
    for origin in ("CONVERSATION", "SCOUT", "LANDSCAPE"):
        if origin in origins:
            return origin
    return "MIGRATION"


class DomainProvisioningService:
    """Deterministic promotion from an edited candidate card to a seed domain."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        candidate_service: CandidateService,
        *,
        source_discovery_enqueuer: (
            Callable[[str], Awaitable[dict]] | None
        ) = None,
    ) -> None:
        self._session_factory = session_factory
        self._candidate_service = candidate_service
        self._source_discovery_enqueuer = source_discovery_enqueuer

    async def promote_candidate(
        self,
        candidate_id: str,
        *,
        create_active: bool = True,
        allow_no_sources: bool = False,
    ) -> dict:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                raise NotFoundError(
                    "候选领域不存在或已被删除。",
                    code=CANDIDATE_NOT_FOUND,
                )
            if candidate.status == "PROMOTED":
                if candidate.promoted_domain_id:
                    return await self._candidate_service.get_candidate(
                        candidate_id
                    )
                raise ConflictError(
                    "候选已标记创建，但缺少对应领域记录。",
                    code=CANDIDATE_ALREADY_PROMOTED,
                )
            if candidate.status != "PENDING_CONFIRMATION":
                raise ConflictError(
                    "候选状态不允许确认创建。",
                    code=CANDIDATE_NOT_READY,
                    data={"status": candidate.status},
                )
            validation = json_dict(candidate.validation_json)
            if validation.get("rejudging"):
                raise ConflictError(
                    "候选正在重新判断，请等待判断完成。",
                    code=CANDIDATE_NOT_READY,
                    data={"validation": validation},
                )
            judgment = (
                await session.get(
                    ProposalJudgment, candidate.judgment_id
                )
                if candidate.judgment_id
                else None
            )
            if judgment is None or judgment.status != "ACCEPTED":
                raise ConflictError(
                    "候选尚未通过判断，暂不能创建。",
                    code=CANDIDATE_NOT_READY,
                    data={
                        "judgment_status": (
                            judgment.status
                            if judgment is not None
                            else None
                        ),
                        "validation": validation,
                    },
                )
            if (
                validation.get("ready") is False
                or validation.get("hard_errors")
                or validation.get("charter_errors")
                or validation.get("admission_errors")
            ):
                raise ConflictError(
                    "候选仍有阻塞校验问题，暂不能创建。",
                    code=CANDIDATE_NOT_READY,
                    data={"validation": validation},
                )
            plan = json_dict(candidate.source_plan_json)
            plan_items = plan.get("items")
            if not isinstance(plan_items, list):
                plan_items = []
            if (
                not plan_items
                and candidate.source_plan_status
                in {"PENDING", "DISCOVERING"}
                and not allow_no_sources
            ):
                raise ConflictError(
                    "信源方案仍在生成；如要先创建为空领域，"
                    "请明确选择“暂无信源先创建”。",
                    code=CANDIDATE_NOT_READY,
                    data={
                        "source_plan_status": (
                            candidate.source_plan_status
                        )
                    },
                )

            await ensure_domain_name_available(
                session, candidate.candidate_name
            )
            domain = SeedDomain(
                id=_new_domain_id(),
                name=candidate.candidate_name,
                accent_color=(
                    candidate.accent_color
                    or await pick_available_domain_color(session)
                ),
                normalized_name=candidate_key(
                    candidate.candidate_name
                ),
                description=candidate.description,
                keywords_json=candidate.keywords_json or "[]",
                core_questions_json=(
                    candidate.core_questions_json or "[]"
                ),
                aliases_json=candidate.aliases_json or "[]",
                scope_includes_json=(
                    candidate.scope_includes_json or "[]"
                ),
                scope_excludes_json=(
                    candidate.scope_excludes_json or "[]"
                ),
                name_basis=candidate.name_basis,
                creation_source=_creation_source(
                    candidate.origins_json
                ),
                created_from_candidate_id=candidate.id,
                charter_version=candidate.charter_version or 1,
                onboarding_status="PENDING_SOURCES",
                source_rejections_json=(
                    candidate.user_rejected_source_ids_json or "[]"
                ),
                is_active=create_active,
            )
            session.add(domain)
            try:
                await session.flush()
                session.add(_root_entity(domain))
                await copy_candidate_rejections(
                    session,
                    candidate_id=candidate.id,
                    domain_id=domain.id,
                )
                # The candidate's source plan was frozen at confirmation time;
                # any in-flight discovery must not write to it afterwards.
                await session.execute(
                    update(BackgroundJob)
                    .where(
                        BackgroundJob.candidate_id == candidate.id,
                        BackgroundJob.job_type == "SOURCE_DISCOVERY",
                        BackgroundJob.status.in_(
                            ("PENDING", "RUNNING")
                        ),
                    )
                    .values(
                        status="CANCELLED",
                        finished_at=utcnow(),
                        error_message=(
                            "候选已确认创建，信源发现任务已取消。"
                        ),
                    )
                )
                await self._bind_planned_sources(
                    session, domain, candidate
                )
                onboarding_status = (
                    await recompute_onboarding_status(
                        session, domain.id
                    )
                )
                candidate.status = "PROMOTED"
                candidate.promoted_domain_id = domain.id
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                if is_domain_name_conflict(exc):
                    logger.warning("候选创建领域写入冲突：%s", exc)
                    raise ConflictError(
                        "领域名称已存在，请使用其他名称。",
                        code=DOMAIN_NAME_EXISTS,
                    ) from exc
                logger.exception("候选创建领域失败 candidate=%s", candidate_id)
                raise

        if (
            onboarding_status == "PENDING_SOURCES"
            and self._source_discovery_enqueuer is not None
        ):
            try:
                await self._source_discovery_enqueuer(domain.id)
            except Exception:
                logger.exception(
                    "晋升后触发领域信源发现失败 domain=%s",
                    domain.id,
                )
        return await self._candidate_service.get_candidate(candidate_id)

    async def _bind_planned_sources(
        self,
        session: AsyncSession,
        domain: SeedDomain,
        candidate: CandidateDomainPool,
    ) -> int:
        plan = json_dict(candidate.source_plan_json)
        items = plan.get("items")
        if not isinstance(items, list):
            return 0
        rejected = set(
            json_list(candidate.user_rejected_source_ids_json)
        )
        edited_fields = set(
            json_dict(candidate.validation_json).get(
                "user_edited_fields"
            )
            or []
        )
        fallback_actor = (
            "USER" if "source_plan" in edited_fields else "WORKFLOW"
        )
        bound = 0
        for raw in items:
            if not isinstance(raw, dict):
                continue
            item_actor = raw.get("origin")
            if item_actor not in {"USER", "WORKFLOW"}:
                item_actor = fallback_actor
            source = await self._resolve_plan_source(
                session,
                raw,
                rejected,
                domain_id=domain.id,
                candidate_id=candidate.id,
                actor=item_actor,
            )
            if source is None:
                continue
            default_reason = (
                "用户在候选卡中确认绑定信源。"
                if item_actor == "USER"
                else "候选确认创建时绑定信源。"
            )
            created = await bind_domain_source(
                session,
                domain_id=domain.id,
                data_source_id=source.id,
                actor=item_actor,
                auto_managed=item_actor == "WORKFLOW",
                reason=(
                    str(raw.get("rationale") or "").strip()
                    or default_reason
                ),
            )
            if created:
                bound += 1
        return bound

    async def _resolve_plan_source(
        self,
        session: AsyncSession,
        raw: dict,
        rejected: set[str],
        *,
        domain_id: str,
        candidate_id: str,
        actor: str,
    ) -> DataSource | None:
        mode = raw.get("mode")
        adapter_type = str(raw.get("adapter_type") or "")
        endpoint = str(raw.get("endpoint_or_query") or "")
        suggestion_id = str(
            raw.get("suggestion_id")
            or suggestion_key(adapter_type, endpoint)
        )
        if suggestion_id in rejected:
            return None
        if mode == "EXISTING":
            source_id = raw.get("existing_source_id")
            if not source_id or source_id in rejected:
                return None
            source = await session.get(DataSource, source_id)
            if source is None or source.retired_at is not None:
                return None
            return source
        if mode != "NEW":
            return None
        validation = str(
            raw.get("validation_status") or "PENDING"
        )
        if (
            adapter_type not in AUTO_SOURCE_ADAPTERS
            or validation != "VALID"
            or not endpoint
        ):
            return None
        config = raw.get("adapter_config")
        if not isinstance(config, dict):
            config = {}
        try:
            endpoint, config = validate_source(
                adapter_type, endpoint, config
            )
        except (AdapterNotAvailable, InvalidAdapterConfig):
            logger.warning(
                "跳过候选信源方案中的非法信源 adapter=%s endpoint=%s",
                adapter_type,
                endpoint,
            )
            return None
        existing = (
            await session.execute(
                select(DataSource).where(
                    DataSource.adapter_type == adapter_type,
                    DataSource.endpoint_or_query == endpoint,
                )
            )
        ).scalars().first()
        if existing is not None:
            if (
                existing.retired_at is not None
                or existing.id in rejected
            ):
                return None
            return existing
        source, _created = await ensure_source(
            session,
            actor=actor,
            name=str(raw.get("name") or endpoint),
            adapter_type=adapter_type,
            endpoint_or_query=endpoint,
            adapter_config=config,
            fetch_interval_sec=int(
                raw.get("fetch_interval_sec") or 21600
            ),
            validation_status="VALID",
            quality_score=raw.get("quality_score"),
            source_category=raw.get("source_category"),
            authority_tier=raw.get("authority_tier"),
            topics=raw.get("topics"),
            domain_id=domain_id,
            candidate_id=candidate_id,
            reason=(
                "用户在候选卡确认的信源方案中创建。"
                if actor == "USER"
                else "候选确认创建时由信源方案自动创建。"
            ),
        )
        return source
