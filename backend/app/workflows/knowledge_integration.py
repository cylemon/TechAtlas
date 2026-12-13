from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    Entity,
    EvidenceLink,
    KnowledgeIntegration,
    Relation,
    SeedDomain,
)
from app.errors import NotFoundError
from app.providers.base import sanitize_message
from app.workflows.orphan_resolver import OrphanResolverService
from app.workflows.relation_review import RelationReviewService

logger = logging.getLogger("techatlas.knowledge_integration")

MAX_PREVIEW_NODES = 2
MAX_PREVIEW_RELATIONS = 8
DEFAULT_PENDING_LIMIT = 2


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json_dict(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _preview_scope() -> dict:
    return {
        "max_hops": 2,
        "max_nodes": MAX_PREVIEW_NODES,
        "max_relations": MAX_PREVIEW_RELATIONS,
    }


def _empty_preview(*, model_mode: str) -> dict:
    return {
        "anchors": [],
        "proposed_nodes": [],
        "proposed_relations": [],
        "proposed_paths": [],
        "proposed_replacements": [],
        "scope": _preview_scope(),
        "model_mode": model_mode,
        "warnings": [],
        "generated_at": _iso(utcnow()),
    }


class KnowledgeIntegrationPlanner:
    """Build an integration preview without writing graph rows."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider_router,
        settings: Settings,
        *,
        orphan_resolver: OrphanResolverService,
        relation_review: RelationReviewService,
    ) -> None:
        self._session_factory = session_factory
        self._provider_router = provider_router
        self._settings = settings
        self._orphan_resolver = orphan_resolver
        self._relation_review = relation_review

    async def plan(
        self,
        item_type: str,
        item_id: str,
        *,
        selection: dict[str, str] | None = None,
    ) -> dict:
        if item_type == "ENTITY":
            return await self._plan_entity(item_id, selection)
        if item_type == "RELATION":
            return await self._plan_relation(item_id, selection)
        raise ValueError(f"不支持的候选知识类型：{item_type}")

    async def _load_item(self, item_type: str, item_id: str):
        async with self._session_factory() as session:
            item = (
                await session.get(Entity, item_id)
                if item_type == "ENTITY"
                else await session.get(Relation, item_id)
                if item_type == "RELATION"
                else None
            )
            if item is None or item.status != "PENDING_ADMISSION":
                return None, None
            domain = await session.get(SeedDomain, item.domain_id)
            evidence_quote = None
            if item_type == "ENTITY":
                evidence_quote = await session.scalar(
                    select(EvidenceLink.evidence_quote)
                    .where(
                        EvidenceLink.target_type == "ENTITY",
                        EvidenceLink.target_id == item.id,
                    )
                    .order_by(EvidenceLink.created_at, EvidenceLink.id)
                    .limit(1)
                )
            return item, (domain, evidence_quote)

    async def _plan_entity(
        self,
        item_id: str,
        selection: dict[str, str] | None,
    ) -> dict:
        item, context = await self._load_item("ENTITY", item_id)
        if item is None or context is None:
            raise NotFoundError(
                "候选实体不存在或已处理。"
            )
        domain, evidence_quote = context
        if domain is None:
            raise NotFoundError("目标领域不存在。")
        plan = await self._orphan_resolver.plan_for_draft(
            domain_id=domain.id,
            name=item.name,
            entity_type=item.entity_type,
            custom_label=item.custom_label,
            evidence_quote=evidence_quote,
            selection=selection,
        )
        preview = _empty_preview(
            model_mode=(
                "LLM_INFERRED"
                if plan.get("can_bridge")
                else (
                    "NO_ANCHOR"
                    if plan.get("note") == "no_anchor"
                    else "NO_PATH"
                )
            )
        )
        preview["anchors"] = [
            {
                "id": anchor.get("id"),
                "name": anchor.get("name"),
                "entity_type": anchor.get("entity_type"),
                "degree": int(anchor.get("degree") or 0),
                "is_root": bool(anchor.get("is_root")),
            }
            for anchor in (plan.get("anchors") or [])
            if anchor.get("id") and anchor.get("name")
        ]
        warnings: list[str] = []
        if plan.get("note") == "no_anchor":
            warnings.append(
                "目标领域暂无可连接的已验证节点，确认后将作为孤岛节点。"
            )
        elif plan.get("note") == "no_reliable_path":
            warnings.append(
                "未找到可靠的连接路径，确认后将作为孤岛节点。"
            )
        elif not plan.get("can_bridge"):
            warnings.append(
                "整合规划未给出连接建议，确认后将作为孤岛节点。"
            )

        steps = list(plan.get("steps") or [])
        bridge_types = dict(plan.get("bridge_types") or {})
        anchor_ids = {
            str(anchor.get("normalized_name") or ""): str(
                anchor.get("id") or ""
            )
            for anchor in (plan.get("anchors") or [])
            if anchor.get("id") and anchor.get("normalized_name")
        }
        bridge_names = {
            str(step.get("target_key") or ""): str(
                step.get("target_name") or ""
            )
            for step in steps
        }
        node_refs: dict[str, str] = {}
        for node_index, (key, entity_type) in enumerate(
            bridge_types.items(), start=1
        ):
            temp_id = f"pn_{node_index}"
            node_refs[key] = temp_id
            preview["proposed_nodes"].append(
                {
                    "temp_id": temp_id,
                    "name": bridge_names.get(key) or key,
                    "entity_type": entity_type,
                    "rationale": plan.get("rationale"),
                    "is_inferred": True,
                }
            )

        cursor_ref = "ITEM"
        relation_refs: list[str] = []
        for index, step in enumerate(steps, start=1):
            target_key = str(step.get("target_key") or "")
            target_ref = node_refs.get(
                target_key
            ) or anchor_ids.get(target_key)
            if target_ref is None:
                warnings.append(
                    "部分连接目标已不在图谱中，相关建议已跳过。"
                )
                break
            temp_id = f"pr_{index}"
            preview["proposed_relations"].append(
                {
                    "temp_id": temp_id,
                    "source_ref": cursor_ref,
                    "source_name": step.get("source_name"),
                    "target_ref": target_ref,
                    "target_name": step.get("target_name"),
                    "relation_type": step.get("relation_type"),
                    "custom_label": None,
                    "rationale": step.get("rationale"),
                    "is_inferred": True,
                }
            )
            relation_refs.append(temp_id)
            cursor_ref = target_ref

        if len(preview["proposed_relations"]) > 1:
            preview["proposed_paths"].append(
                {
                    "temp_id": "pp_1",
                    "steps": [
                        {
                            "source_ref": relation["source_ref"],
                            "relation_type": relation["relation_type"],
                            "target_ref": relation["target_ref"],
                        }
                        for relation in preview["proposed_relations"]
                    ],
                    "relation_refs": relation_refs,
                    "rationale": plan.get("rationale"),
                }
            )
        preview["warnings"] = warnings
        return {
            "preview": preview,
            "warnings": warnings,
            "final_ref": cursor_ref if relation_refs else None,
        }

    async def _plan_relation(
        self,
        item_id: str,
        selection: dict[str, str] | None,
    ) -> dict:
        item, _context = await self._load_item("RELATION", item_id)
        if item is None:
            raise NotFoundError(
                "候选关系不存在或已处理。"
            )
        plan = await self._relation_review.plan_replacement(
            item.domain_id, item.id, selection=selection
        )
        status = str(plan.get("status") or "")
        if status in {"MISSING", "STALE"}:
            raise NotFoundError(
                "候选关系或端点已变化，无法生成整合预览。"
            )
        preview = _empty_preview(
            model_mode=(
                "LLM_REPLACEMENT"
                if status == "PLANNED"
                else "DIRECT_KEPT"
            )
        )
        anchors: list[dict] = []
        seen_ids: set[str] = set()
        for anchor in plan.get("anchors") or []:
            anchor_id = str(anchor.get("id") or "")
            if not anchor_id or anchor_id in seen_ids:
                continue
            seen_ids.add(anchor_id)
            anchors.append(
                {
                    "id": anchor_id,
                    "name": anchor.get("name"),
                    "entity_type": anchor.get("entity_type"),
                    "degree": int(anchor.get("degree") or 0),
                    "is_root": bool(anchor.get("is_root")),
                }
            )
        for node in plan.get("candidate_nodes") or []:
            node_id = str(node.get("id") or "")
            if not node_id or node_id in seen_ids:
                continue
            seen_ids.add(node_id)
            anchors.append(
                {
                    "id": node_id,
                    "name": node.get("name"),
                    "entity_type": node.get("entity_type"),
                    "degree": int(node.get("degree") or 0),
                    "is_root": False,
                }
            )
        preview["anchors"] = anchors
        warnings: list[str] = []
        replacement = plan.get("replacement")
        if replacement:
            preview["proposed_replacements"].append(
                {
                    "temp_id": "prep_1",
                    "relation_id": item.id,
                    "target": "ITEM",
                    "replacement_steps": [
                        {
                            "source_ref": step.get("source_id"),
                            "source_id": step.get("source_id"),
                            "source_name": step.get("source_name"),
                            "relation_type": step.get("relation_type"),
                            "target_ref": step.get("target_id"),
                            "target_id": step.get("target_id"),
                            "target_name": step.get("target_name"),
                            "rationale": step.get("rationale"),
                        }
                        for step in (replacement.get("steps") or [])
                    ],
                    "rationale": replacement.get("rationale"),
                    "is_inferred": True,
                }
            )
        elif status == "KEPT":
            warnings.append(
                "直接关系仍然更准确，未给出替代路径。"
            )
        preview["warnings"] = warnings
        return {
            "preview": preview,
            "warnings": warnings,
            "final_ref": None,
        }


class KnowledgeIntegrationRunner:
    """Enqueue and drain ``KNOWLEDGE_INTEGRATION`` jobs."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        planner: KnowledgeIntegrationPlanner,
        background_jobs,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._planner = planner
        self._jobs = background_jobs
        self._settings = settings

    # ------------------------------------------------------------- enqueue
    async def enqueue_items(
        self,
        *,
        item_ids: list[str],
        domain_id: str | None = None,
        judgment_id: str | None = None,
    ) -> dict:
        jobs: list[dict] = []
        for item_id in dict.fromkeys(item_ids):
            try:
                job = await self.enqueue_item(
                    item_id,
                    trigger_source="EVENT",
                    judgment_id=judgment_id,
                )
            except NotFoundError:
                continue
            if job:
                jobs.append(job)
        return {
            "job_ids": [job["job_id"] for job in jobs],
            "queued": len(jobs),
            "domain_id": domain_id,
            "judgment_id": judgment_id,
        }

    async def enqueue_item(
        self,
        item_id: str,
        *,
        trigger_source: str = "SYSTEM",
        judgment_id: str | None = None,
    ) -> dict:
        async with self._session_factory() as session:
            item_type, domain_id = await self._item_ref(
                session, item_id
            )
            if item_type is None or domain_id is None:
                raise NotFoundError(
                    "候选知识不存在或已处理。"
                )
            active = (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.job_type
                        == "KNOWLEDGE_INTEGRATION",
                        BackgroundJob.pending_item_id == item_id,
                        BackgroundJob.status.in_(
                            ("PENDING", "RUNNING")
                        ),
                    )
                    .order_by(
                        BackgroundJob.created_at.desc(),
                        BackgroundJob.id.desc(),
                    )
                    .limit(1)
                )
            ).scalars().first()
            if active is not None:
                return {
                    "job_id": active.id,
                    "status": active.status,
                    "job_type": active.job_type,
                    "item_id": item_id,
                }
            integration = await session.get(
                KnowledgeIntegration, item_id
            )
            if integration is None:
                integration = KnowledgeIntegration(
                    item_id=item_id,
                    item_type=item_type,
                    domain_id=domain_id,
                    judgment_id=judgment_id,
                    status="NOT_STARTED",
                )
                session.add(integration)
            if integration.status in {"ACCEPTED", "DELETED"}:
                return {
                    "job_id": "",
                    "status": integration.status,
                    "job_type": "KNOWLEDGE_INTEGRATION",
                    "item_id": item_id,
                }
            integration.status = "REINTEGRATING"
            integration.error_message = None
            job = BackgroundJob(
                id=_new_id("job"),
                job_type="KNOWLEDGE_INTEGRATION",
                status="PENDING",
                domain_id=domain_id,
                pending_item_id=item_id,
                trigger_source=trigger_source,
                input_json=_dump(
                    {
                        "item_id": item_id,
                        "item_type": item_type,
                        "judgment_id": judgment_id,
                    }
                ),
                progress_json=_dump(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待规划候选知识整合。",
                    }
                ),
            )
            session.add(job)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                active = (
                    await session.execute(
                        select(BackgroundJob)
                        .where(
                            BackgroundJob.job_type
                            == "KNOWLEDGE_INTEGRATION",
                            BackgroundJob.pending_item_id
                            == item_id,
                            BackgroundJob.status.in_(
                                ("PENDING", "RUNNING")
                            ),
                        )
                        .order_by(
                            BackgroundJob.created_at.desc(),
                            BackgroundJob.id.desc(),
                        )
                        .limit(1)
                    )
                ).scalars().first()
                if active is None:
                    raise
                return {
                    "job_id": active.id,
                    "status": active.status,
                    "job_type": active.job_type,
                    "item_id": item_id,
                }
            return {
                "job_id": job.id,
                "status": job.status,
                "job_type": job.job_type,
                "item_id": item_id,
            }

    async def enqueue_due(
        self,
        *,
        limit: int | None = None,
    ) -> dict:
        limit = max(
            1,
            int(
                limit
                or self._settings
                .knowledge_integration_enqueue_limit
            ),
        )
        await self._ensure_integration_rows(limit=limit)
        active_job = (
            select(BackgroundJob.id)
            .where(
                BackgroundJob.job_type == "KNOWLEDGE_INTEGRATION",
                BackgroundJob.pending_item_id
                == KnowledgeIntegration.item_id,
                BackgroundJob.status.in_(("PENDING", "RUNNING")),
            )
            .exists()
        )
        async with self._session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(KnowledgeIntegration)
                        .where(
                            KnowledgeIntegration.status.in_(
                                ("NOT_STARTED", "REINTEGRATING")
                            ),
                            ~active_job,
                        )
                        .order_by(
                            KnowledgeIntegration.created_at,
                            KnowledgeIntegration.item_id,
                        )
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        queued = 0
        for row in rows:
            try:
                job = await self.enqueue_item(
                    row.item_id, trigger_source="SYSTEM"
                )
            except NotFoundError:
                continue
            if job.get("job_id"):
                queued += 1
        return {"queued": queued}

    async def _ensure_integration_rows(
        self, *, limit: int
    ) -> int:
        async with self._session_factory() as session:
            entity_rows = (
                await session.execute(
                    select(Entity.id, Entity.domain_id, Entity.judgment_id)
                    .outerjoin(
                        KnowledgeIntegration,
                        KnowledgeIntegration.item_id == Entity.id,
                    )
                    .where(
                        Entity.status == "PENDING_ADMISSION",
                        Entity.is_root.is_(False),
                        KnowledgeIntegration.item_id.is_(None),
                    )
                    .order_by(Entity.created_at, Entity.id)
                    .limit(limit)
                )
            ).all()
            relation_rows = (
                await session.execute(
                    select(
                        Relation.id,
                        Relation.domain_id,
                        Relation.judgment_id,
                    )
                    .outerjoin(
                        KnowledgeIntegration,
                        KnowledgeIntegration.item_id == Relation.id,
                    )
                    .where(
                        Relation.status == "PENDING_ADMISSION",
                        KnowledgeIntegration.item_id.is_(None),
                    )
                    .order_by(Relation.created_at, Relation.id)
                    .limit(limit)
                )
            ).all()
            entity_ids = {row[0] for row in entity_rows}
            created = 0
            for item_id, domain_id, judgment_id in [
                *entity_rows,
                *relation_rows,
            ]:
                session.add(
                    KnowledgeIntegration(
                        item_id=item_id,
                        item_type=(
                            "ENTITY"
                            if item_id in entity_ids
                            else "RELATION"
                        ),
                        domain_id=domain_id,
                        judgment_id=judgment_id,
                        status="NOT_STARTED",
                    )
                )
                created += 1
            if created:
                await session.commit()
            return created

    # --------------------------------------------------------------- run
    async def run_pending(
        self,
        limit: int | None = None,
    ) -> dict:
        limit = max(
            1,
            int(
                limit
                or self._settings
                .knowledge_integration_concurrency
            ),
        )
        job_ids = await self._jobs.pending_job_ids(
            job_type="KNOWLEDGE_INTEGRATION", limit=limit
        )
        summary = {
            "processed": 0,
            "completed": 0,
            "failed": 0,
        }
        for job_id in job_ids:
            summary["processed"] += 1
            try:
                status = await self.run_job(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "候选知识整合任务失败 job=%s", job_id
                )
                await self._jobs.fail(
                    job_id,
                    message="候选知识整合失败，请重试。",
                )
                summary["failed"] += 1
                continue
            if status == "COMPLETED":
                summary["completed"] += 1
            elif status == "FAILED":
                summary["failed"] += 1
        return summary

    async def run_job(self, job_id: str) -> str:
        job = await self._jobs.mark_running(job_id)
        if job is None:
            return "IGNORED"
        payload = job.get("input") or {}
        item_id = str(
            payload.get("item_id")
            or job.get("pending_item_id")
            or ""
        )
        item_type = str(payload.get("item_type") or "")
        if not item_id:
            await self._jobs.fail(
                job_id, message="整合任务缺少候选知识。"
            )
            return "FAILED"
        try:
            async with self._session_factory() as session:
                item_type, domain_id = await self._item_ref(
                    session, item_id
                )
                if item_type is None or domain_id is None:
                    await self._mark_closed(item_id)
                    await self._jobs.complete(
                        job_id,
                        result={
                            "item_id": item_id,
                            "status": "SKIPPED",
                        },
                        progress={
                            "stage": "COMPLETED",
                            "percent": 100,
                            "message": "候选知识已处理，跳过整合。",
                        },
                        summary="候选知识已处理，跳过整合。",
                    )
                    return "COMPLETED"
                integration = await session.get(
                    KnowledgeIntegration, item_id
                )
                if integration is None:
                    integration = KnowledgeIntegration(
                        item_id=item_id,
                        item_type=item_type,
                        domain_id=domain_id,
                        status="RUNNING",
                    )
                    session.add(integration)
                else:
                    integration.status = "RUNNING"
                    integration.error_message = None
                    integration.attempts = int(
                        integration.attempts or 0
                    ) + 1
                    integration.updated_at = utcnow()
                await session.commit()

            planned = await self._planner.plan(
                item_type, item_id
            )
            preview = dict(planned.get("preview") or {})
            warnings = list(planned.get("warnings") or [])

            async with self._session_factory() as session:
                item_type_now, domain_id_now = await self._item_ref(
                    session, item_id
                )
                integration = await session.get(
                    KnowledgeIntegration, item_id
                )
                if integration is None:
                    return "IGNORED"
                if (
                    item_type_now is None
                    or domain_id_now is None
                ):
                    integration.status = "ACCEPTED"
                    integration.updated_at = utcnow()
                    await session.commit()
                    await self._jobs.complete(
                        job_id,
                        result={
                            "item_id": item_id,
                            "status": "ACCEPTED",
                        },
                        progress={
                            "stage": "COMPLETED",
                            "percent": 100,
                            "message": "候选知识已在确认前完成处理。",
                        },
                        summary="候选知识已完成处理。",
                    )
                    return "COMPLETED"
                integration.status = "READY"
                integration.preview_json = _dump(preview)
                integration.generated_preview_json = _dump(
                    preview
                )
                integration.generated_at = utcnow()
                integration.error_message = None
                integration.updated_at = utcnow()
                await session.commit()

            node_count = len(
                preview.get("proposed_nodes") or []
            )
            relation_count = len(
                preview.get("proposed_relations") or []
            )
            replacement_count = len(
                preview.get("proposed_replacements") or []
            )
            await self._jobs.complete(
                job_id,
                result={
                    "item_id": item_id,
                    "item_type": item_type,
                    "status": "READY",
                    "proposed_nodes": node_count,
                    "proposed_relations": relation_count,
                    "proposed_replacements": replacement_count,
                    "warnings": warnings,
                },
                progress={
                    "stage": "COMPLETED",
                    "percent": 100,
                    "message": "候选知识整合预览已生成。",
                },
                summary="候选知识整合预览已生成。",
            )
            return "COMPLETED"
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            message = sanitize_message(str(exc)) or (
                "候选知识整合失败，请重试。"
            )
            await self._mark_failed(item_id, message)
            await self._jobs.fail(
                job_id, message=message
            )
            return "FAILED"

    # ------------------------------------------------------------ helpers
    async def _item_ref(
        self,
        session: AsyncSession,
        item_id: str,
    ) -> tuple[str | None, str | None]:
        entity = await session.get(Entity, item_id)
        if (
            entity is not None
            and entity.status == "PENDING_ADMISSION"
            and not entity.is_root
        ):
            return "ENTITY", entity.domain_id
        relation = await session.get(Relation, item_id)
        if (
            relation is not None
            and relation.status == "PENDING_ADMISSION"
        ):
            return "RELATION", relation.domain_id
        return None, None

    async def _mark_closed(self, item_id: str) -> None:
        async with self._session_factory() as session:
            integration = await session.get(
                KnowledgeIntegration, item_id
            )
            if integration is None:
                return
            if integration.status not in {"ACCEPTED", "DELETED"}:
                integration.status = "ACCEPTED"
                integration.updated_at = utcnow()
                await session.commit()

    async def _mark_failed(
        self, item_id: str, message: str
    ) -> None:
        if not item_id:
            return
        async with self._session_factory() as session:
            integration = await session.get(
                KnowledgeIntegration, item_id
            )
            if integration is None:
                return
            integration.status = "FAILED"
            integration.error_message = message[:1000]
            integration.updated_at = utcnow()
            await session.commit()


class KnowledgeIntegrationScheduler:
    """Enqueue missing previews and drain integration jobs in the background."""

    def __init__(
        self,
        runner: KnowledgeIntegrationRunner,
        interval_sec: float,
    ) -> None:
        self._runner = runner
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(),
            name="techatlas-knowledge-integration-scheduler",
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        enqueued = await self._runner.enqueue_due()
        summary = await self._runner.run_pending()
        summary.update(enqueued)
        return summary

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval_sec)
                summary = await self.run_once()
                if summary.get("queued") or summary.get("processed"):
                    logger.info(
                        "候选知识整合调度 queued=%s processed=%s "
                        "completed=%s failed=%s",
                        summary.get("queued"),
                        summary.get("processed"),
                        summary.get("completed"),
                        summary.get("failed"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("候选知识整合调度器运行失败")
