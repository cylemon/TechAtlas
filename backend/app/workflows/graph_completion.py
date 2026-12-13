from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    AtlasAction,
    BackgroundJob,
    Entity,
    Relation,
    SeedDomain,
)
from app.errors import ValidationError
from app.services.background_jobs import BackgroundJobService
from app.services.execution_runs import (
    apply_execution_job_status,
    mark_execution_degraded,
    track_execution_unit,
)
from app.workflows.orphan_resolver import (
    OrphanResolverService,
    empty_resolution_summary,
)
from app.workflows.relation_review import RelationReviewService

logger = logging.getLogger("techatlas.graph_completion")

JOB_TYPE = "GRAPH_BRIDGE"
DEFAULT_PENDING_LIMIT = 1


def _new_job_id() -> str:
    return f"job_{uuid.uuid4().hex[:12]}"


def _json_loads(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _entity_ids(payload: dict) -> list[str]:
    values = payload.get("entity_ids")
    if not isinstance(values, list):
        return []
    return list(
        dict.fromkeys(
            str(value) for value in values if isinstance(value, str) and value
        )
    )


class GraphCompletionService:
    """Background graph completion jobs.

    ``BRIDGE`` jobs are enqueued after a user accepts knowledge candidates.
    They only infer orphan bridges (``AI_INFERRED``) and never write facts or
    evidence links. ``ENRICH`` continues to use the existing domain
    enrichment service; this facade is the public name for both modes.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        background_jobs: BackgroundJobService,
        orphan_resolver: OrphanResolverService,
        relation_review: RelationReviewService,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = background_jobs
        self._orphan_resolver = orphan_resolver
        self._relation_review = relation_review
        self._settings = settings
        self._tick_lock = asyncio.Lock()

    # ------------------------------------------------------------- enqueue
    async def enqueue_bridge(
        self,
        domain_id: str,
        entity_ids: list[str],
        *,
        trigger_source: str = "EVENT",
    ) -> dict:
        requested = list(dict.fromkeys(entity_ids))
        async with self._session_factory() as session:
            eligible = await self._eligible_entity_ids(
                session, domain_id, requested
            )
            if not eligible:
                return {
                    "job_id": None,
                    "domain_id": domain_id,
                    "entity_count": 0,
                    "skipped": "NO_ORPHAN",
                }
            active = await self._active_job(session, domain_id)
            if active is not None:
                payload = _json_loads(active.input_json)
                known = set(_entity_ids(payload))
                missing = [
                    entity_id
                    for entity_id in eligible
                    if entity_id not in known
                ]
                if not missing:
                    return self._job_summary(active, 0)
                if active.status == "PENDING":
                    payload["domain_id"] = domain_id
                    payload["entity_ids"] = [
                        *payload.get("entity_ids", []),
                        *missing,
                    ]
                    active.input_json = json.dumps(
                        payload, ensure_ascii=False
                    )
                    await session.commit()
                    return self._job_summary(active, len(missing))
                # The running job already claimed its input; queue the
                # newly accepted entities as a follow-up job.
                eligible = missing

            job = BackgroundJob(
                id=_new_job_id(),
                job_type=JOB_TYPE,
                status="PENDING",
                domain_id=domain_id,
                trigger_source=trigger_source,
                input_json=json.dumps(
                    {
                        "domain_id": domain_id,
                        "entity_ids": eligible,
                        "mode": "BRIDGE",
                    },
                    ensure_ascii=False,
                ),
                progress_json=json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待为已接受的知识节点补全图谱路径。",
                    },
                    ensure_ascii=False,
                ),
            )
            session.add(job)
            await session.commit()
            return self._job_summary(job, len(eligible))

    async def enqueue_relink(
        self,
        domain_id: str,
        *,
        entity_ids: list[str] | None = None,
        trigger_source: str = "MANUAL",
        offset: int = 0,
    ) -> dict:
        """Queue a relation re-score job.

        Passing ``entity_ids`` scopes the review to that node's one-hop
        neighborhood. Without IDs the job reviews all verified direct edges
        across the whole domain.
        """
        requested = list(dict.fromkeys(entity_ids or []))
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise ValidationError(
                    "目标领域不存在或已被删除。"
                )
            if requested:
                valid = set(
                    (
                        await session.execute(
                            select(Entity.id).where(
                                Entity.id.in_(requested),
                                Entity.domain_id == domain_id,
                                Entity.status == "VERIFIED",
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                requested = [
                    entity_id
                    for entity_id in requested
                    if entity_id in valid
                ]
                if not requested:
                    raise ValidationError(
                        "没有可重算关系的有效节点。"
                    )

            active = (
                (
                    await session.execute(
                        select(BackgroundJob)
                        .where(
                            BackgroundJob.job_type == JOB_TYPE,
                            BackgroundJob.domain_id == domain_id,
                            BackgroundJob.status.in_(
                                ("PENDING", "RUNNING")
                            ),
                        )
                        .order_by(
                            BackgroundJob.created_at,
                            BackgroundJob.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            requested_scope = (
                "NEIGHBORHOOD" if requested else "DOMAIN"
            )
            for job in active:
                payload = _json_loads(job.input_json)
                if payload.get("mode") != "RELINK":
                    continue
                active_scope = payload.get("scope") or (
                    "NEIGHBORHOOD"
                    if _entity_ids(payload)
                    else "DOMAIN"
                )
                if (
                    active_scope == "DOMAIN"
                    or requested_scope == "DOMAIN"
                ):
                    summary = self._job_summary(job, 0)
                    summary.update(
                        {
                            "scope": active_scope,
                            "queued": False,
                        }
                    )
                    return summary
                known = set(_entity_ids(payload))
                missing = [
                    entity_id
                    for entity_id in requested
                    if entity_id not in known
                ]
                if not missing:
                    summary = self._job_summary(job, 0)
                    summary.update(
                        {
                            "scope": active_scope,
                            "queued": False,
                        }
                    )
                    return summary
                if job.status == "PENDING":
                    payload["entity_ids"] = [
                        *_entity_ids(payload),
                        *missing,
                    ]
                    job.input_json = json.dumps(
                        payload, ensure_ascii=False
                    )
                    await session.commit()
                    summary = self._job_summary(
                        job, len(missing)
                    )
                    summary.update(
                        {
                            "scope": active_scope,
                            "queued": True,
                        }
                    )
                    return summary
                # A running neighborhood job already claimed its input;
                # queue the newly changed neighborhoods as a follow-up.
                requested = missing

            scope = (
                "NEIGHBORHOOD" if requested else "DOMAIN"
            )
            job = BackgroundJob(
                id=_new_job_id(),
                job_type=JOB_TYPE,
                status="PENDING",
                domain_id=domain_id,
                trigger_source=trigger_source,
                input_json=json.dumps(
                    {
                        "mode": "RELINK",
                        "domain_id": domain_id,
                        "entity_ids": requested,
                        "scope": scope,
                        "offset": max(0, int(offset)),
                    },
                    ensure_ascii=False,
                ),
                progress_json=json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": (
                            "等待复核邻域内的关系。"
                            if scope == "NEIGHBORHOOD"
                            else "等待重算领域内的关系。"
                        ),
                    },
                    ensure_ascii=False,
                ),
            )
            session.add(job)
            await session.commit()
            summary = self._job_summary(job, len(requested))
            summary.update({"scope": scope, "queued": True})
            return summary

    async def _eligible_entity_ids(
        self,
        session: AsyncSession,
        domain_id: str,
        entity_ids: list[str],
    ) -> list[str]:
        if not entity_ids:
            return []
        rows = (
            (
                await session.execute(
                    select(Entity.id).where(
                        Entity.id.in_(entity_ids),
                        Entity.domain_id == domain_id,
                        Entity.status == "VERIFIED",
                        Entity.is_orphan.is_(True),
                        Entity.is_root.is_(False),
                        Entity.is_inferred.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        return list(dict.fromkeys(rows))

    async def _active_job(
        self, session: AsyncSession, domain_id: str
    ) -> BackgroundJob | None:
        return (
            await session.execute(
                select(BackgroundJob)
                .where(
                    BackgroundJob.job_type == JOB_TYPE,
                    BackgroundJob.domain_id == domain_id,
                    BackgroundJob.status.in_(("PENDING", "RUNNING")),
                )
                .order_by(
                    BackgroundJob.created_at, BackgroundJob.id
                )
                .limit(1)
            )
        ).scalars().first()

    @staticmethod
    def _job_summary(job: BackgroundJob, added: int = 0) -> dict:
        return {
            "job_id": job.id,
            "domain_id": job.domain_id,
            "status": job.status,
            "entity_count": added,
            "job_type": job.job_type,
        }

    async def repair_no_anchor_jobs(self) -> int:
        """Requeue completed bridge jobs that previously found no anchor.

        Older builds excluded the domain root from the anchor pool. A domain
        that only had its root plus newly admitted orphans therefore produced
        ``no_anchor`` results and left every node disconnected. The root is
        now a bootstrap anchor; this one-time repair lets historical jobs run
        again without looping when the model still declines to connect them.
        """
        repaired = 0
        async with self._session_factory() as session:
            jobs = (
                (
                    await session.execute(
                        select(BackgroundJob).where(
                            BackgroundJob.job_type == JOB_TYPE,
                            BackgroundJob.status == "COMPLETED",
                        )
                    )
                )
                .scalars()
                .all()
            )
            for job in jobs:
                payload = _json_loads(job.input_json)
                if payload.get("root_anchor_retry"):
                    continue
                progress = _json_loads(job.progress_json)
                result = progress.get("result")
                if not isinstance(result, dict):
                    continue
                if int(result.get("no_anchor") or 0) <= 0:
                    continue
                payload["root_anchor_retry"] = True
                job.input_json = json.dumps(
                    payload, ensure_ascii=False
                )
                job.status = "PENDING"
                job.started_at = None
                job.finished_at = None
                job.error_message = None
                job.progress_json = json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": (
                            "正在用领域根节点重新尝试补全孤岛。"
                        ),
                    },
                    ensure_ascii=False,
                )
                repaired += 1
            if repaired:
                await session.commit()
        if repaired:
            logger.info(
                "已重新排队无锚点图谱补全任务 count=%s", repaired
            )
        return repaired

    # ------------------------------------------------------------ scheduler
    async def run_pending(
        self, limit: int = DEFAULT_PENDING_LIMIT
    ) -> dict:
        if self._tick_lock.locked():
            return {
                "processed": 0,
                "completed": 0,
                "failed": 0,
                "busy": True,
            }
        async with self._tick_lock:
            job_ids = await self._jobs.pending_job_ids(
                job_type=JOB_TYPE, limit=limit
            )
            summary = {
                "processed": 0,
                "completed": 0,
                "failed": 0,
                "busy": False,
            }
            for job_id in job_ids:
                summary["processed"] += 1
                try:
                    status = await self.run_job(job_id)
                except Exception:
                    logger.exception(
                        "图谱补全任务意外失败 job=%s", job_id
                    )
                    status = "FAILED"
                if status == "COMPLETED":
                    summary["completed"] += 1
                elif status == "FAILED":
                    summary["failed"] += 1
            return summary

    async def _patch_preview_action(
        self,
        action_id: str | None,
        patch: dict,
    ) -> None:
        if not action_id:
            return
        async with self._session_factory() as session:
            action = await session.get(AtlasAction, action_id)
            if (
                action is None
                or action.status != "AWAITING_CONFIRMATION"
            ):
                return
            result = _json_loads(action.result_json)
            result.update(patch)
            action.result_json = json.dumps(
                result, ensure_ascii=False
            )
            action.updated_at = utcnow()
            await session.commit()

    async def _run_draft_preview(
        self, job_id: str, payload: dict
    ) -> str:
        action_id = payload.get("action_id")
        domain_id = payload.get("domain_id")
        entity = payload.get("entity") or {}
        if (
            not isinstance(domain_id, str)
            or not isinstance(entity, dict)
            or not isinstance(entity.get("name"), str)
            or not isinstance(entity.get("entity_type"), str)
        ):
            await self._jobs.fail(
                job_id, message="图谱编辑预览缺少实体信息。"
            )
            await self._patch_preview_action(
                action_id,
                {
                    "preview_status": "FAILED",
                    "preview_error": "图谱编辑预览缺少实体信息。",
                    "options": ["CANCEL"],
                },
            )
            return "FAILED"
        if not await self._jobs.set_progress(
            job_id,
            {
                "stage": "PLANNING",
                "percent": 30,
                "message": "正在推断新节点与现有图谱的关系。",
            },
        ):
            return "CANCELLED"
        try:
            plan = await self._orphan_resolver.plan_for_draft(
                domain_id=domain_id,
                name=entity["name"],
                entity_type=entity["entity_type"],
                custom_label=(
                    entity.get("custom_label")
                    if isinstance(
                        entity.get("custom_label"), str
                    )
                    else None
                ),
                selection=payload.get("selection"),
            )
        except Exception as exc:  # noqa: BLE001 - retryable job
            logger.warning(
                "图谱编辑关系预览失败 job=%s error=%s",
                job_id,
                type(exc).__name__,
            )
            await self._patch_preview_action(
                action_id,
                {
                    "preview_status": "FAILED",
                    "preview_error": "关系推断失败，请稍后重试。",
                    "options": ["CANCEL"],
                },
            )
            await self._jobs.fail(
                job_id, message="关系推断失败，请稍后重试。"
            )
            return "FAILED"

        can_bridge = bool(plan.get("can_bridge"))
        steps = plan.get("steps") or []
        bridge_types = plan.get("bridge_types") or {}
        preview_entities = [
            {
                "name": key,
                "entity_type": bridge_type,
                "custom_label": None,
                "custom_definition": None,
                "rationale": plan.get("rationale"),
            }
            for key, bridge_type in bridge_types.items()
        ]
        preview_relations = [
            {
                "source": step.get("source_name"),
                "target": step.get("target_name"),
                "relation_type": step.get("relation_type"),
                "custom_label": None,
                "rationale": step.get("rationale"),
            }
            for step in steps
        ]
        preview_output = {
            "can_bridge": can_bridge,
            "steps": steps,
            "rationale": plan.get("rationale"),
            "bridge_types": bridge_types,
            "note": plan.get("note"),
        }
        await self._patch_preview_action(
            action_id,
            {
                "preview_status": "READY",
                "preview_job_id": job_id,
                "preview_items": {
                    "entities": preview_entities,
                    "relations": preview_relations,
                },
                "preview_output": preview_output,
                "preview_error": None,
                "options": ["CONFIRM", "CANCEL"],
            },
        )
        await self._jobs.complete(
            job_id,
            result={
                "can_bridge": can_bridge,
                "relation_count": len(preview_relations),
                "note": plan.get("note"),
            },
            progress={
                "stage": "COMPLETED",
                "percent": 100,
                "message": "关系预览已生成，等待用户确认。",
            },
            summary=(
                f"已生成 {len(preview_relations)} 条关系建议。"
                if can_bridge
                else "未找到可靠关系，节点可保持孤立。"
            ),
        )
        return "COMPLETED"

    async def _run_relink(
        self, job_id: str, payload: dict
    ) -> str:
        domain_id = payload.get("domain_id")
        entity_ids = _entity_ids(payload)
        scope = payload.get("scope") or (
            "NEIGHBORHOOD" if entity_ids else "DOMAIN"
        )
        try:
            review_offset = max(0, int(payload.get("offset") or 0))
        except (TypeError, ValueError):
            review_offset = 0
        if not domain_id or (
            scope == "NEIGHBORHOOD" and not entity_ids
        ):
            await self._jobs.fail(
                job_id, message="重连任务缺少目标领域或节点。"
            )
            return "FAILED"
        if not await self._jobs.set_progress(
            job_id,
            {
                "stage": "RELINKING",
                "percent": 20,
                "message": (
                    "正在为新节点重新推断关系。"
                    if entity_ids
                    else "正在准备复核领域内的关系。"
                ),
            },
        ):
            return "CANCELLED"

        bridge_result: dict | None = None
        if entity_ids:
            try:
                bridge_result = (
                    await self._orphan_resolver.resolve_for_entities(
                        domain_id=domain_id,
                        entity_ids=entity_ids,
                        include_inferred=True,
                        selection=payload.get("selection"),
                    )
                )
            except Exception as exc:  # noqa: BLE001 - review can continue
                logger.warning(
                    "图谱重连桥接阶段失败 job=%s error=%s",
                    job_id,
                    type(exc).__name__,
                )
                bridge_result = empty_resolution_summary(
                    attempted=len(entity_ids)
                )
                bridge_result["failed"] = len(entity_ids)

        if not await self._jobs.set_progress(
            job_id,
            {
                "stage": "REVIEWING",
                "percent": 60,
                "message": "正在复核关系并寻找更优路径。",
            },
        ):
            return "CANCELLED"
        try:
            result = await self._relation_review.review_domain(
                domain_id,
                entity_ids=(
                    entity_ids
                    if scope == "NEIGHBORHOOD"
                    else None
                ),
                offset=review_offset,
                selection=payload.get("selection"),
            )
        except Exception as exc:  # noqa: BLE001 - retryable job
            logger.warning(
                "关系重算失败 job=%s error=%s",
                job_id,
                type(exc).__name__,
            )
            await self._jobs.fail(
                job_id, message="关系重算失败，请稍后重试。"
            )
            return "FAILED"
        if bridge_result is not None:
            result["bridge"] = bridge_result
            if bridge_result.get("failed"):
                mark_execution_degraded("重连桥接阶段部分失败。")

        examined = int(result.get("examined") or 0)
        failed = int(result.get("failed") or 0)
        if failed:
            mark_execution_degraded("关系复核部分失败。")
        if examined > 0 and failed >= examined:
            await self._jobs.fail(
                job_id,
                message="关系重算失败，请稍后重试。",
                progress={
                    "stage": "FAILED",
                    "percent": 100,
                    "message": "关系重算失败，请稍后重试。",
                    "result": result,
                },
            )
            return "FAILED"

        summary = (
            f"关系重算完成：复核 {examined} 条关系，"
            f"替代 {result.get('replaced', 0)} 条，"
            f"保留 {result.get('kept', 0)} 条。"
        )
        if bridge_result is not None:
            summary += (
                f" 新节点连接 {bridge_result.get('resolved', 0)} 个，"
                f"保持孤立 {bridge_result.get('kept', 0)} 个。"
            )
        await self._jobs.complete(
            job_id,
            result=result,
            progress={
                "stage": "COMPLETED",
                "percent": 100,
                "message": summary,
                "result": result,
            },
            summary=summary,
        )
        return "COMPLETED"

    async def sweep_stale_domains(
        self, limit: int | None = None
    ) -> dict:
        """Queue weekly catch-up reviews for changed domains.

        A domain is due when its graph changed after the last completed
        whole-domain RELINK, or when that review was truncated and has a
        next page. Domains with no reviewable edges are skipped without
        calling the model.
        """
        domain_limit = max(
            1,
            int(
                limit
                if limit is not None
                else self._settings.relation_review_sweep_domain_limit
            ),
        )
        candidates: list[tuple[str, int]] = []
        examined = 0
        async with self._session_factory() as session:
            domain_ids = list(
                (
                    await session.execute(
                        select(SeedDomain.id)
                        .where(SeedDomain.is_active.is_(True))
                        .order_by(SeedDomain.id)
                    )
                )
                .scalars()
                .all()
            )
            for domain_id in domain_ids:
                examined += 1
                if (
                    await self._active_relink_job(
                        session, domain_id
                    )
                    is not None
                ):
                    continue
                last = await self._latest_domain_relink(
                    session, domain_id
                )
                last_result = (
                    _json_loads(last.result_json)
                    if last is not None
                    else {}
                )
                truncated = bool(last_result.get("truncated"))
                offset = (
                    int(
                        last_result.get("next_offset")
                        or last_result.get("examined")
                        or 0
                    )
                    if truncated
                    else 0
                )
                watermark = await self._domain_change_watermark(
                    session, domain_id
                )
                stale = (
                    last is None
                    or last.finished_at is None
                    or (
                        watermark is not None
                        and watermark > last.finished_at
                    )
                )
                if not stale and not truncated:
                    continue
                if not await self._relation_review.has_reviewable_edges(
                    domain_id
                ):
                    continue
                candidates.append((domain_id, offset))
                if len(candidates) >= domain_limit:
                    break

        queued = 0
        scopes: list[str] = []
        for domain_id, offset in candidates:
            summary = await self.enqueue_relink(
                domain_id,
                trigger_source="SCHEDULE",
                offset=offset,
            )
            if summary.get("queued"):
                queued += 1
                scopes.append(str(summary.get("scope") or "DOMAIN"))
        return {
            "examined_domains": examined,
            "due_domains": len(candidates),
            "queued": queued,
            "scopes": scopes,
        }

    async def _active_relink_job(
        self, session: AsyncSession, domain_id: str
    ) -> BackgroundJob | None:
        jobs = (
            (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.job_type == JOB_TYPE,
                        BackgroundJob.domain_id == domain_id,
                        BackgroundJob.status.in_(
                            ("PENDING", "RUNNING")
                        ),
                    )
                    .order_by(
                        BackgroundJob.created_at, BackgroundJob.id
                    )
                )
            )
            .scalars()
            .all()
        )
        for job in jobs:
            if _json_loads(job.input_json).get("mode") == "RELINK":
                return job
        return None

    async def _latest_domain_relink(
        self, session: AsyncSession, domain_id: str
    ) -> BackgroundJob | None:
        jobs = (
            (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.job_type == JOB_TYPE,
                        BackgroundJob.domain_id == domain_id,
                        BackgroundJob.status == "COMPLETED",
                    )
                    .order_by(
                        BackgroundJob.finished_at.desc(),
                        BackgroundJob.created_at.desc(),
                        BackgroundJob.id.desc(),
                    )
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        for job in jobs:
            payload = _json_loads(job.input_json)
            if payload.get("mode") != "RELINK":
                continue
            scope = payload.get("scope") or (
                "NEIGHBORHOOD"
                if _entity_ids(payload)
                else "DOMAIN"
            )
            if scope == "DOMAIN":
                return job
        return None

    @staticmethod
    async def _domain_change_watermark(
        session: AsyncSession, domain_id: str
    ) -> datetime | None:
        entity_watermark = await session.scalar(
            select(func.max(Entity.updated_at)).where(
                Entity.domain_id == domain_id
            )
        )
        relation_watermark = await session.scalar(
            select(func.max(Relation.updated_at)).where(
                Relation.domain_id == domain_id
            )
        )
        values = [
            value
            for value in (entity_watermark, relation_watermark)
            if value is not None
        ]
        return max(values) if values else None

    async def run_job(self, job_id: str) -> str:
        job = await self._jobs.get_job(job_id)
        if job.get("status") != "PENDING":
            return await self._run_job(job_id)
        async with track_execution_unit(
            "graph_completion",
            trigger_source=str(
                job.get("trigger_source") or "SYSTEM"
            ),
            run_ref_type="JOB",
            run_ref_id=job_id,
        ):
            status = await self._run_job(job_id)
            apply_execution_job_status(status)
            return status

    async def _run_job(self, job_id: str) -> str:
        claimed = await self._jobs.mark_running(job_id)
        if claimed is None:
            return "SKIPPED"
        payload = claimed.get("input") or {}
        domain_id = claimed.get("domain_id") or payload.get("domain_id")
        if payload.get("mode") == "DRAFT_PREVIEW":
            return await self._run_draft_preview(
                job_id, payload
            )
        if payload.get("mode") == "RELINK":
            return await self._run_relink(job_id, payload)
        entity_ids = _entity_ids(payload)
        if not domain_id or not entity_ids:
            await self._jobs.fail(
                job_id, message="图谱补全任务缺少目标领域或节点。"
            )
            return "FAILED"
        if not await self._jobs.set_progress(
            job_id,
            {
                "stage": "BRIDGING",
                "percent": 25,
                "message": "正在为孤岛节点推理图谱桥梁。",
            },
        ):
            return "CANCELLED"
        try:
            result = await self._orphan_resolver.resolve_for_entities(
                domain_id=domain_id,
                entity_ids=entity_ids,
                include_inferred=False,
            )
        except Exception as exc:  # noqa: BLE001 - keep job retryable
            logger.warning(
                "图谱补全失败 domain=%s error=%s",
                domain_id,
                type(exc).__name__,
            )
            result = empty_resolution_summary(
                attempted=len(entity_ids)
            )
            result["failed"] = len(entity_ids)
        if result.get("failed"):
            mark_execution_degraded("部分孤岛补全失败。")
        if result.get("failed") and not result.get("resolved"):
            await self._jobs.fail(
                job_id,
                message="图谱补全失败，请稍后重试。",
                progress={
                    "stage": "FAILED",
                    "percent": 100,
                    "message": "图谱补全失败，请稍后重试。",
                    "result": result,
                },
            )
            return "FAILED"
        await self._jobs.complete(
            job_id,
            result=result,
            progress={
                "stage": "COMPLETED",
                "percent": 100,
                "message": "图谱补全完成。",
                "result": result,
            },
            summary=(
                f"图谱补全完成：{result.get('resolved', 0)} 个孤岛"
                f"已连接，{result.get('kept', 0)} 个保持孤岛。"
            ),
        )
        return "COMPLETED"


class GraphCompletionScheduler:
    """Poll queued graph-completion jobs without blocking the API."""

    def __init__(
        self,
        service: GraphCompletionService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-graph-completion-scheduler"
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        return await self._service.run_pending()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval_sec)
                summary = await self.run_once()
                if summary.get("processed"):
                    logger.info(
                        "图谱补全调度完成 processed=%s completed=%s "
                        "failed=%s",
                        summary.get("processed"),
                        summary.get("completed"),
                        summary.get("failed"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("图谱补全调度器运行失败")


class RelationReviewSweepScheduler:
    """Weekly change-watermark sweep for stale direct edges."""

    def __init__(
        self,
        service: GraphCompletionService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(60.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-relation-review-sweep"
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        return await self._service.sweep_stale_domains()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval_sec)
                summary = await self.run_once()
                if summary.get("queued"):
                    logger.info(
                        "关系复核兜底扫描完成 examined=%s due=%s "
                        "queued=%s",
                        summary.get("examined_domains"),
                        summary.get("due_domains"),
                        summary.get("queued"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("关系复核兜底扫描失败")
