from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    DataSource,
    DomainSource,
    Entity,
    Relation,
    SeedDomain,
    SourceDomainProcessing,
)
from app.errors import ConflictError, NotFoundError, ValidationError
from app.ingestion.service import DataSourceService
from app.providers.base import sanitize_message
from app.services.background_jobs import BackgroundJobService
from app.workflows.extraction import MAX_ATTEMPTS, ExtractionService

logger = logging.getLogger("techatlas.domain_refresh")

JOB_TYPE = "DOMAIN_REFRESH"
DEFAULT_PENDING_LIMIT = 2
DOMAIN_NOT_FOUND = 40403
DOMAIN_REFRESH_NO_SOURCES = 42206
DOMAIN_REFRESH_PAUSED = 40905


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


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


class DomainRefreshService:
    """Fetch a domain's active sources and analyze the current window on demand.

    This is the local-first counterpart to scheduled ingestion: the user
    explicitly asks one domain to catch up, so the subscription baseline is
    bypassed for that domain and the fetched window is queued for the normal
    evidence-gated extraction pipeline. Candidates still wait in the
    knowledge-admission queue; nothing reaches the canvas before confirmation.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        background_jobs: BackgroundJobService,
        data_sources: DataSourceService,
        extraction: ExtractionService,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._jobs = background_jobs
        self._data_sources = data_sources
        self._extraction = extraction
        self._tick_lock = asyncio.Lock()

    # ------------------------------------------------------------- enqueue
    async def enqueue(self, domain_id: str) -> dict:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise NotFoundError(
                    "领域不存在或已被删除。", code=DOMAIN_NOT_FOUND
                )
            if not domain.is_active:
                raise ConflictError(
                    "领域已停用，启用后才能采集并分析。",
                    code=DOMAIN_REFRESH_PAUSED,
                )
            sources = (
                (
                    await session.execute(
                        select(DataSource)
                        .join(
                            DomainSource,
                            DomainSource.data_source_id
                            == DataSource.id,
                        )
                        .where(
                            DomainSource.domain_id == domain_id,
                            DataSource.status == "ACTIVE",
                        )
                        .order_by(DataSource.name, DataSource.id)
                    )
                )
                .scalars()
                .all()
            )
            if not sources:
                raise ValidationError(
                    "该领域没有启用中的订阅信源，请先编辑领域并订阅至少一个已启用的信源。",
                    code=DOMAIN_REFRESH_NO_SOURCES,
                )
            existing = await self._active_job(session, domain_id)
            if existing is not None:
                return self._job_summary(existing)

            job = BackgroundJob(
                id=_new_job_id(),
                job_type=JOB_TYPE,
                status="PENDING",
                domain_id=domain_id,
                trigger_source="MANUAL",
                input_json=json.dumps(
                    {
                        "domain_id": domain_id,
                        "source_ids": [source.id for source in sources],
                    },
                    ensure_ascii=False,
                ),
                progress_json=json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待采集领域信源。",
                    },
                    ensure_ascii=False,
                ),
            )
            session.add(job)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                existing = await self._active_job(session, domain_id)
                if existing is not None:
                    return self._job_summary(existing)
                raise
            return self._job_summary(job)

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
                        "领域按需采集任务意外失败 job=%s", job_id
                    )
                    status = "FAILED"
                if status == "COMPLETED":
                    summary["completed"] += 1
                elif status == "FAILED":
                    summary["failed"] += 1
            return summary

    async def run_job(self, job_id: str) -> str:
        claimed = await self._jobs.mark_running(job_id)
        if claimed is None:
            return "SKIPPED"
        input_payload = claimed.get("input") or {}
        domain_id = claimed.get("domain_id") or input_payload.get(
            "domain_id"
        )
        if not domain_id:
            await self._jobs.fail(
                job_id, message="任务缺少目标领域。"
            )
            return "FAILED"

        try:
            if not await self._set_progress(
                job_id,
                "FETCHING",
                5,
                "正在读取领域信源。",
            ):
                return "CANCELLED"

            domain_name, domain_active, sources = await self._load_scope(
                domain_id
            )
            if domain_name is None or not domain_active:
                return await self._fail(
                    job_id, "领域不存在或已停用。"
                )
            if not sources:
                return await self._fail(
                    job_id, "该领域没有启用中的订阅信源。"
                )

            source_results: list[dict] = []
            fetch_ok = 0
            fetch_failed = 0
            raw_item_count = 0
            new_source_count = 0
            dispatched_count = 0
            total = len(sources)
            for index, source in enumerate(sources, start=1):
                percent = 10 + int(35 * (index - 1) / max(1, total))
                if not await self._set_progress(
                    job_id,
                    "FETCHING",
                    percent,
                    f"正在抓取信源 {index}/{total}：{source['name']}",
                ):
                    return "CANCELLED"
                item: dict = {
                    "source_id": source["id"],
                    "name": source["name"],
                }
                try:
                    queued = await self._data_sources.create_manual_job(
                        source["id"],
                        refresh_domain_id=domain_id,
                    )
                except (NotFoundError, ConflictError, ValidationError) as exc:
                    item["status"] = "SKIPPED"
                    item["reason"] = exc.message
                    source_results.append(item)
                    continue
                except Exception as exc:  # noqa: BLE001 - per-source failure
                    item["status"] = "FAILED"
                    item["error"] = sanitize_message(
                        str(exc) or exc.__class__.__name__
                    )[:300]
                    source_results.append(item)
                    fetch_failed += 1
                    continue

                if (
                    queued.get("refresh_domain_id") != domain_id
                    and queued.get("status") in ("PENDING", "RUNNING")
                ):
                    item["status"] = "SKIPPED"
                    item["reason"] = (
                        "该信源正在执行其他抓取任务，本次跳过。"
                    )
                    source_results.append(item)
                    continue

                final = await self._data_sources.run_job_now(
                    queued["job_id"],
                    wait_timeout_sec=max(
                        30.0,
                        self._settings.source_fetch_timeout_sec * 2,
                    ),
                )
                item.update(
                    {
                        "job_id": final["job_id"],
                        "status": final["status"],
                        "raw_item_count": int(
                            final.get("raw_item_count") or 0
                        ),
                        "new_source_count": int(
                            final.get("new_source_count") or 0
                        ),
                        "dispatched_count": int(
                            final.get("dispatched_count") or 0
                        ),
                        "error": final.get("error_message"),
                    }
                )
                if final["status"] == "COMPLETED":
                    fetch_ok += 1
                    raw_item_count += item["raw_item_count"]
                    new_source_count += item["new_source_count"]
                    dispatched_count += item["dispatched_count"]
                elif final["status"] == "FAILED":
                    fetch_failed += 1
                else:
                    item["reason"] = "抓取任务仍在运行，稍后会继续分析。"
                source_results.append(item)

            if fetch_ok == 0:
                errors = [
                    item.get("error")
                    for item in source_results
                    if item.get("error")
                ]
                message = (
                    f"信源抓取失败：{errors[0]}"
                    if errors
                    else "没有信源可执行本次采集。"
                )
                return await self._fail(job_id, message[:500])

            # A manual click is an explicit retry request: reopen rows that
            # exhausted their automatic retries so the user is not stuck with
            # historical failures that never become pending again.
            requeued_failed = await self._requeue_failed_rows(domain_id)
            if not await self._set_progress(
                job_id,
                "ANALYZING",
                55,
                (
                    "正在分析领域内容（最多 "
                    f"{self._settings.domain_refresh_analysis_limit} 条）。"
                ),
            ):
                return "CANCELLED"
            analysis = await self._extraction.run_pending_for_domain(
                domain_id,
                limit=self._settings.domain_refresh_analysis_limit,
                wait_sec=180.0,
            )
            if analysis.get("no_model"):
                return await self._fail(
                    job_id,
                    "未配置可用的后台模型，无法分析内容。请先在系统设置中配置模型。",
                )
            if analysis.get("busy"):
                return await self._fail(
                    job_id, "抽取流水线正忙，请稍后重试。"
                )

            counts = await self._collect_counts(domain_id)
            failure_messages = list(
                analysis.get("failure_messages") or []
            )
            for message in counts.get("failure_messages") or []:
                if message not in failure_messages:
                    failure_messages.append(message)
            failure_messages = failure_messages[:3]

            if (
                analysis.get("processed")
                and analysis.get("failed") == analysis.get("processed")
            ):
                detail = (
                    failure_messages[0]
                    if failure_messages
                    else "请检查模型配置。"
                )
                return await self._fail(
                    job_id, f"内容分析全部失败：{detail}"[:500]
                )

            result = {
                "domain_id": domain_id,
                "domain_name": domain_name,
                "sources": source_results,
                "sources_total": total,
                "sources_fetched": fetch_ok,
                "sources_failed": fetch_failed,
                "raw_item_count": raw_item_count,
                "new_source_count": new_source_count,
                "dispatched_count": dispatched_count,
                "requeued_failed_count": requeued_failed,
                "analysis": analysis,
                "analysis_processed": analysis.get("processed", 0),
                "analysis_done": analysis.get("done", 0),
                "analysis_skipped": analysis.get("skipped", 0),
                "analysis_failed": analysis.get("failed", 0),
                "entities_created": analysis.get(
                    "entities_created", 0
                ),
                "relations_created": analysis.get(
                    "relations_created", 0
                ),
                **counts,
                "failure_messages": failure_messages,
            }
            pending_total = int(
                counts.get("pending_entity_count", 0)
            ) + int(counts.get("pending_relation_count", 0))
            if pending_total:
                summary = (
                    "分析完成："
                    f"{counts.get('pending_entity_count', 0)} 个节点、"
                    f"{counts.get('pending_relation_count', 0)} 条关系待确认。"
                )
            elif analysis.get("processed"):
                summary = (
                    f"已分析 {analysis['processed']} 条内容，"
                    "未产生新的知识候选。"
                )
                if analysis.get("skipped"):
                    summary += (
                        f"（{analysis['skipped']} 条与领域无关）"
                    )
            else:
                summary = "没有需要分析的新内容。"
            if counts.get("pending_processing_count"):
                summary += (
                    " 还有 "
                    f"{counts['pending_processing_count']} 条内容待分析。"
                )
            if analysis.get("failed"):
                summary += f" {analysis['failed']} 条分析失败。"
            await self._jobs.complete(
                job_id,
                result=result,
                progress={
                    "stage": "COMPLETED",
                    "percent": 100,
                    "message": summary,
                },
                summary=summary,
            )
            return "COMPLETED"
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - job failure is a state
            logger.exception("领域按需采集失败 job=%s", job_id)
            message = sanitize_message(
                str(exc) or exc.__class__.__name__
            )[:500]
            await self._jobs.fail(job_id, message=message)
            return "FAILED"

    # ------------------------------------------------------------ helpers
    async def _load_scope(
        self, domain_id: str
    ) -> tuple[str | None, bool, list[dict]]:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                return None, False, []
            source_rows = (
                (
                    await session.execute(
                        select(DataSource)
                        .join(
                            DomainSource,
                            DomainSource.data_source_id
                            == DataSource.id,
                        )
                        .where(
                            DomainSource.domain_id == domain_id,
                            DataSource.status == "ACTIVE",
                        )
                        .order_by(DataSource.name, DataSource.id)
                    )
                )
                .scalars()
                .all()
            )
            return (
                domain.name,
                bool(domain.is_active),
                [
                    {"id": source.id, "name": source.name}
                    for source in source_rows
                ],
            )

    async def _requeue_failed_rows(self, domain_id: str) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                update(SourceDomainProcessing)
                .where(
                    SourceDomainProcessing.domain_id == domain_id,
                    SourceDomainProcessing.status == "FAILED",
                )
                .values(
                    status="PENDING",
                    attempts=0,
                    last_error=None,
                    next_retry_at=None,
                    updated_at=utcnow(),
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def _collect_counts(self, domain_id: str) -> dict:
        async with self._session_factory() as session:
            pending_entities = int(
                await session.scalar(
                    select(func.count())
                    .select_from(Entity)
                    .where(
                        Entity.domain_id == domain_id,
                        Entity.status == "PENDING_ADMISSION",
                        Entity.is_root.is_(False),
                    )
                )
                or 0
            )
            pending_relations = int(
                await session.scalar(
                    select(func.count())
                    .select_from(Relation)
                    .where(
                        Relation.domain_id == domain_id,
                        Relation.status == "PENDING_ADMISSION",
                    )
                )
                or 0
            )
            pending_processing = int(
                await session.scalar(
                    select(func.count())
                    .select_from(SourceDomainProcessing)
                    .where(
                        SourceDomainProcessing.domain_id == domain_id,
                        SourceDomainProcessing.status == "PENDING",
                    )
                )
                or 0
            )
            failed_processing = int(
                await session.scalar(
                    select(func.count())
                    .select_from(SourceDomainProcessing)
                    .where(
                        SourceDomainProcessing.domain_id == domain_id,
                        SourceDomainProcessing.status == "FAILED",
                        SourceDomainProcessing.attempts
                        >= MAX_ATTEMPTS,
                    )
                )
                or 0
            )
            errors = (
                (
                    await session.execute(
                        select(SourceDomainProcessing.last_error)
                        .where(
                            SourceDomainProcessing.domain_id == domain_id,
                            SourceDomainProcessing.status == "FAILED",
                            SourceDomainProcessing.last_error.is_not(None),
                        )
                        .distinct()
                        .limit(3)
                    )
                )
                .scalars()
                .all()
            )
        return {
            "pending_entity_count": pending_entities,
            "pending_relation_count": pending_relations,
            "pending_processing_count": pending_processing,
            "failed_processing_count": failed_processing,
            "failure_messages": [
                sanitize_message(error)[:300]
                for error in errors
                if error
            ],
        }

    async def _set_progress(
        self,
        job_id: str,
        stage: str,
        percent: int,
        message: str,
    ) -> bool:
        return await self._jobs.set_progress(
            job_id,
            {
                "stage": stage,
                "percent": percent,
                "message": message,
            },
        )

    async def _fail(self, job_id: str, message: str) -> str:
        await self._jobs.fail(job_id, message=message[:500])
        return "FAILED"

    async def _active_job(
        self, session: AsyncSession, domain_id: str
    ) -> BackgroundJob | None:
        return await session.scalar(
            select(BackgroundJob)
            .where(
                BackgroundJob.domain_id == domain_id,
                BackgroundJob.job_type == JOB_TYPE,
                BackgroundJob.status.in_(("PENDING", "RUNNING")),
            )
            .order_by(
                BackgroundJob.created_at.desc(),
                BackgroundJob.id.desc(),
            )
            .limit(1)
        )

    @staticmethod
    def _job_summary(job: BackgroundJob) -> dict:
        return {
            "job_id": job.id,
            "status": job.status,
            "progress": _json_loads(job.progress_json),
            "result": (
                _json_loads(job.result_json)
                if job.result_json
                else None
            ),
            "error_message": job.error_message,
            "created_at": _iso_utc(job.created_at),
            "finished_at": _iso_utc(job.finished_at),
        }


class DomainRefreshScheduler:
    """Poll queued on-demand domain refreshes without blocking the API."""

    def __init__(
        self,
        service: DomainRefreshService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-domain-refresh-scheduler"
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
                        "领域按需采集调度完成 processed=%s completed=%s "
                        "failed=%s",
                        summary.get("processed"),
                        summary.get("completed"),
                        summary.get("failed"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                logger.exception("领域按需采集调度器运行失败")
