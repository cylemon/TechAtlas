from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import AtlasAction, BackgroundJob
from app.errors import ConflictError, NotFoundError

logger = logging.getLogger("techatlas.background_jobs")

JobFinishedHook = Callable[[str], Awaitable[None]]


def _json_loads(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _job_label(job_type: str) -> str:
    return {
        "DOMAIN_CURATION": "旧版领域策展",
        "DOMAIN_PROFILE": "领域画像生成",
        "DOMAIN_ENRICHMENT": "领域补全",
        "DOMAIN_REFRESH": "领域知识采集",
        "SOURCE_DISCOVERY": "信源发现",
        "SOURCE_AUDIT": "信源审计",
        "GRAPH_BRIDGE": "图谱补全",
        "PROPOSAL_JUDGMENT": "提案判断",
        "KNOWLEDGE_INTEGRATION": "候选知识整合",
        "BRIEFING_GENERATION": "简报生成",
    }.get(job_type, "后台")


def _result_key(job_type: str) -> str | None:
    return {
        "DOMAIN_CURATION": "curation_result",
        "DOMAIN_PROFILE": "profile_result",
        "DOMAIN_ENRICHMENT": "enrichment_result",
        "DOMAIN_REFRESH": "refresh_result",
        "SOURCE_DISCOVERY": "source_result",
        "SOURCE_AUDIT": "source_result",
        "GRAPH_BRIDGE": "graph_bridge_result",
        "PROPOSAL_JUDGMENT": "proposal_judgment_result",
        "KNOWLEDGE_INTEGRATION": "knowledge_integration_result",
        "BRIEFING_GENERATION": "briefing_result",
    }.get(job_type)


class BackgroundJobService:
    """Read/control thin background jobs and keep their action in sync."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        on_job_finished: JobFinishedHook | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._on_job_finished = on_job_finished

    async def get_job(self, job_id: str) -> dict:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None:
                raise NotFoundError(f"后台任务不存在：{job_id}")
            return self._payload(job)

    async def pending_job_ids(
        self, *, job_type: str, limit: int = 3
    ) -> list[str]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(BackgroundJob.id)
                    .where(
                        BackgroundJob.job_type == job_type,
                        BackgroundJob.status == "PENDING",
                    )
                    .order_by(
                        BackgroundJob.created_at, BackgroundJob.id
                    )
                    .limit(limit)
                )
            ).scalars().all()
        return list(rows)

    async def recover_interrupted(self) -> int:
        recovered = 0
        async with self._session_factory() as session:
            jobs = (
                await session.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.job_type.in_(
                            (
                                "DOMAIN_PROFILE",
                                "DOMAIN_ENRICHMENT",
                                "DOMAIN_REFRESH",
                                "SOURCE_DISCOVERY",
                                "SOURCE_AUDIT",
                                "GRAPH_BRIDGE",
                                "PROPOSAL_JUDGMENT",
                                "KNOWLEDGE_INTEGRATION",
                                "BRIEFING_GENERATION",
                            )
                        ),
                        BackgroundJob.status == "RUNNING",
                    )
                )
            ).scalars().all()
            for job in jobs:
                job.status = "PENDING"
                job.started_at = None
                job.finished_at = None
                job.progress_json = json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "应用重启后重新排队。",
                    },
                    ensure_ascii=False,
                )
                job.error_message = None
                action = (
                    await session.get(AtlasAction, job.action_id)
                    if job.action_id
                    else None
                )
                if action is not None:
                    action.status = "RUNNING"
                    action.error_message = None
                    self._sync_action(
                        action,
                        job,
                        extra={"summary": "后台任务已在重启后重新排队。"},
                    )
                recovered += 1
            if recovered:
                await session.commit()
        return recovered

    # ----------------------------------------------------------- lifecycle
    async def mark_running(self, job_id: str) -> dict | None:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None or job.status != "PENDING":
                return None
            action = (
                await session.get(AtlasAction, job.action_id)
                if job.action_id
                else None
            )
            if action is not None and action.status == "CANCELLED":
                job.status = "CANCELLED"
                job.finished_at = utcnow()
                job.progress_json = json.dumps(
                    {
                        "stage": "CANCELLED",
                        "percent": 0,
                        "message": "动作已取消，任务未执行。",
                    },
                    ensure_ascii=False,
                )
                await session.commit()
                return None
            job.status = "RUNNING"
            job.started_at = utcnow()
            job.finished_at = None
            job.error_message = None
            job.progress_json = json.dumps(
                {
                    "stage": "QUEUED",
                    "percent": 5,
                    "message": "后台任务已启动。",
                },
                ensure_ascii=False,
            )
            if action is not None:
                action.status = "RUNNING"
                action.error_message = None
                self._sync_action(
                    action,
                    job,
                    extra={
                        "summary": (
                            f"{_job_label(job.job_type)}任务已开始执行。"
                        )
                    },
                )
            await session.commit()
            return self._payload(job)

    async def set_progress(
        self,
        job_id: str,
        progress: dict,
        *,
        action_status: str | None = None,
    ) -> bool:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None or job.status != "RUNNING":
                return False
            job.progress_json = json.dumps(
                progress, ensure_ascii=False
            )
            action = (
                await session.get(AtlasAction, job.action_id)
                if job.action_id
                else None
            )
            if action is not None:
                if action_status is not None:
                    action.status = action_status
                self._sync_action(action, job)
            await session.commit()
            return True

    async def complete(
        self,
        job_id: str,
        *,
        result: dict,
        progress: dict,
        summary: str,
    ) -> None:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None or job.status != "RUNNING":
                return
            job.status = "COMPLETED"
            job.progress_json = json.dumps(
                progress, ensure_ascii=False
            )
            job.result_json = json.dumps(
                result, ensure_ascii=False
            )
            job.error_message = None
            job.finished_at = utcnow()
            action = (
                await session.get(AtlasAction, job.action_id)
                if job.action_id
                else None
            )
            if action is not None:
                action.status = "COMPLETED"
                action.error_message = None
                extra = {
                    "summary": summary,
                    "options": [],
                    "job_result": result,
                }
                result_key = _result_key(job.job_type)
                if result_key is not None:
                    extra[result_key] = result
                self._sync_action(action, job, extra=extra)
            await session.commit()
        await self._notify_finished(job_id)

    async def fail(
        self,
        job_id: str,
        *,
        message: str,
        progress: dict | None = None,
    ) -> None:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None or job.status in {
                "COMPLETED",
                "CANCELLED",
            }:
                return
            failure_progress = progress or {
                "stage": "FAILED",
                "percent": 100,
                "message": message,
            }
            job.status = "FAILED"
            job.progress_json = json.dumps(
                failure_progress, ensure_ascii=False
            )
            job.error_message = message
            job.finished_at = utcnow()
            action = (
                await session.get(AtlasAction, job.action_id)
                if job.action_id
                else None
            )
            if action is not None:
                action.status = "FAILED"
                action.error_message = message
                self._sync_action(
                    action,
                    job,
                    extra={
                        "summary": (
                            f"{_job_label(job.job_type)}任务失败。"
                        ),
                        "options": [],
                        "error": message,
                    },
                )
            await session.commit()
        await self._notify_finished(job_id)

    async def _notify_finished(self, job_id: str) -> None:
        if self._on_job_finished is None:
            return
        try:
            await self._on_job_finished(job_id)
        except Exception:
            logger.exception(
                "后台任务完成回调失败 job=%s", job_id
            )

    async def retry_job(self, job_id: str) -> dict:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None:
                raise NotFoundError(f"后台任务不存在：{job_id}")
            if job.status != "FAILED":
                raise ConflictError("只有失败的后台任务可以重试。")
            job.status = "PENDING"
            job.error_message = None
            job.result_json = None
            job.started_at = None
            job.finished_at = None
            job.progress_json = json.dumps(
                {
                    "stage": "QUEUED",
                    "percent": 0,
                    "message": "任务已重新排队。",
                },
                ensure_ascii=False,
            )
            action = (
                await session.get(AtlasAction, job.action_id)
                if job.action_id
                else None
            )
            if action is not None:
                action.status = "RUNNING"
                action.error_message = None
                self._sync_action(
                    action,
                    job,
                    extra={"summary": "后台任务已重新排队。"},
                )
            await session.commit()
            return self._payload(job)

    async def cancel_job(self, job_id: str) -> dict:
        async with self._session_factory() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None:
                raise NotFoundError(f"后台任务不存在：{job_id}")
            if job.status == "COMPLETED":
                raise ConflictError("已完成的后台任务不能取消。")
            if job.status != "CANCELLED":
                job.status = "CANCELLED"
                job.finished_at = utcnow()
                job.progress_json = json.dumps(
                    {
                        "stage": "CANCELLED",
                        "percent": 0,
                        "message": "任务已取消。",
                    },
                    ensure_ascii=False,
                )
                action = (
                    await session.get(AtlasAction, job.action_id)
                    if job.action_id
                    else None
                )
                if action is not None:
                    action.status = "CANCELLED"
                    action.error_message = None
                    self._sync_action(
                        action,
                        job,
                        extra={
                            "summary": (
                                f"{_job_label(job.job_type)}任务已取消。"
                            ),
                            "options": [],
                        },
                    )
                await session.commit()
            return self._payload(job)

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _sync_action(
        action: AtlasAction,
        job: BackgroundJob,
        *,
        extra: dict | None = None,
    ) -> None:
        result = _json_loads(action.result_json)
        result.update(
            {
                "job_id": job.id,
                "job_status": job.status,
                "progress": _json_loads(job.progress_json),
            }
        )
        if extra:
            result.update(extra)
        action.result_json = json.dumps(
            result, ensure_ascii=False
        )
        action.updated_at = utcnow()

    @staticmethod
    def _payload(job: BackgroundJob) -> dict:
        return {
            "job_id": job.id,
            "job_type": job.job_type,
            "status": job.status,
            "trigger_source": job.trigger_source,
            "action_id": job.action_id,
            "domain_id": job.domain_id,
            "candidate_id": job.candidate_id,
            "pending_item_id": job.pending_item_id,
            "input": _json_loads(job.input_json),
            "progress": _json_loads(job.progress_json),
            "result": (
                _json_loads(job.result_json)
                if job.result_json
                else None
            ),
            "error_message": job.error_message,
            "created_at": _iso(job.created_at),
            "started_at": _iso(job.started_at),
            "finished_at": _iso(job.finished_at),
        }
