"""Execution-unit run recording for observability.

Writes are queued to a dedicated worker so instrumentation never waits on
the business database, which may already hold a SQLite write transaction.
The recorder is process-wide and best-effort: when no service is configured
(unit tests or a degraded startup), every helper becomes a no-op.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import ExecutionRun
from app.providers.base import sanitize_message
from app.providers.usage import normalize_usage
from app.services.execution_units import (
    EXECUTION_UNIT_BY_KEY,
    EXECUTION_UNITS,
    ExecutionUnitProfile,
)

logger = logging.getLogger("techatlas.execution_runs")

_STATUS_PRIORITY = {
    "SUCCEEDED": 0,
    "DEGRADED": 1,
    "CANCELLED": 2,
    "FAILED": 3,
}

_ERROR_LIMIT = 300
_QUEUE_LIMIT = 5000
_FLUSH_TIMEOUT_SEC = 5.0


def _new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:12]}"


@dataclass
class ExecutionRunHandle:
    id: str
    profile: ExecutionUnitProfile
    trigger_source: str
    parent_run_id: str | None
    run_ref_type: str | None
    run_ref_id: str | None
    started_at: datetime
    started_monotonic: float
    status_override: str | None = None
    error_message: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0
    usage_missing: bool = False
    usage_seen: bool = False
    model_duration_ms: int = 0
    provider_id: str | None = None
    model_id: str | None = None

    @property
    def unit_key(self) -> str:
        return self.profile.key

    @property
    def unit_type(self) -> str:
        return self.profile.unit_type

    @property
    def display_name(self) -> str:
        return self.profile.display_name

    def _set_status(self, status: str, message: str | None = None) -> None:
        current = self.status_override or "SUCCEEDED"
        if _STATUS_PRIORITY[status] >= _STATUS_PRIORITY[current]:
            self.status_override = status
            if message:
                self.error_message = message[:_ERROR_LIMIT]

    def mark_degraded(self, message: str | None = None) -> None:
        self._set_status("DEGRADED", message)

    def mark_failed(self, message: str | None = None) -> None:
        self._set_status("FAILED", message)

    def mark_cancelled(self, message: str | None = None) -> None:
        self._set_status("CANCELLED", message)

    def record_usage(
        self,
        usage: dict | None,
        *,
        provider_id: str | None,
        model_id: str | None,
        duration_ms: int,
    ) -> None:
        self.llm_calls += 1
        self.model_duration_ms += max(0, int(duration_ms))
        if provider_id:
            self.provider_id = provider_id
        if model_id:
            self.model_id = model_id
        normalized = normalize_usage(usage)
        if normalized is None:
            self.usage_missing = True
            return
        self.usage_seen = True
        prompt = normalized.get("prompt_tokens")
        completion = normalized.get("completion_tokens")
        total = normalized.get("total_tokens")
        if prompt is not None:
            self.prompt_tokens += prompt
        if completion is not None:
            self.completion_tokens += completion
        if total is not None:
            self.total_tokens += total


class _NoopExecutionRun:
    """No-op handle used when observability is not configured."""

    def mark_degraded(self, message: str | None = None) -> None:
        return None

    def mark_failed(self, message: str | None = None) -> None:
        return None

    def mark_cancelled(self, message: str | None = None) -> None:
        return None

    def record_usage(
        self,
        usage: dict | None,
        *,
        provider_id: str | None,
        model_id: str | None,
        duration_ms: int,
    ) -> None:
        return None


@dataclass(frozen=True)
class _StartOperation:
    handle: ExecutionRunHandle


@dataclass(frozen=True)
class _FinishOperation:
    run_id: str
    status: str
    finished_at: datetime
    duration_ms: int
    model_duration_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    llm_calls: int
    usage_missing: bool
    provider_id: str | None
    model_id: str | None
    error_message: str | None


_Operation = _StartOperation | _FinishOperation


class ExecutionRunService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory
        self._queue: asyncio.Queue[_Operation] = asyncio.Queue(
            maxsize=_QUEUE_LIMIT
        )
        self._worker_task: asyncio.Task[None] | None = None

    def create_handle(
        self,
        unit_key: str,
        *,
        trigger_source: str,
        parent_run_id: str | None,
        run_ref_type: str | None,
        run_ref_id: str | None,
    ) -> ExecutionRunHandle:
        profile = EXECUTION_UNIT_BY_KEY.get(unit_key)
        if profile is None:
            raise ValueError(f"未知执行单元：{unit_key}")
        now = utcnow()
        handle = ExecutionRunHandle(
            id=_new_run_id(),
            profile=profile,
            trigger_source=trigger_source or "EVENT",
            parent_run_id=parent_run_id,
            run_ref_type=run_ref_type,
            run_ref_id=run_ref_id,
            started_at=now,
            started_monotonic=time.monotonic(),
        )
        self._enqueue(_StartOperation(handle=handle))
        return handle

    def finish_handle(self, handle: ExecutionRunHandle) -> None:
        finished = utcnow()
        duration_ms = max(
            0,
            int((time.monotonic() - handle.started_monotonic) * 1000),
        )
        self._enqueue(
            _FinishOperation(
                run_id=handle.id,
                status=handle.status_override or "SUCCEEDED",
                finished_at=finished,
                duration_ms=duration_ms,
                model_duration_ms=handle.model_duration_ms,
                prompt_tokens=(
                    handle.prompt_tokens
                    if handle.usage_seen
                    else None
                ),
                completion_tokens=(
                    handle.completion_tokens
                    if handle.usage_seen
                    else None
                ),
                total_tokens=(
                    handle.total_tokens
                    if handle.usage_seen
                    else None
                ),
                llm_calls=handle.llm_calls,
                usage_missing=handle.usage_missing,
                provider_id=handle.provider_id,
                model_id=handle.model_id,
                error_message=handle.error_message,
            )
        )

    def _enqueue(self, operation: _Operation) -> None:
        try:
            self._queue.put_nowait(operation)
        except asyncio.QueueFull:
            logger.warning(
                "执行单元运行队列已满，丢弃一条记录。"
            )

    def start_worker(self) -> None:
        if self._worker_task is not None:
            return
        self._worker_task = asyncio.create_task(
            self._worker(), name="techatlas-execution-runs"
        )

    async def flush(self) -> None:
        task = self._worker_task
        if task is None or task.done():
            return
        try:
            await asyncio.wait_for(
                self._queue.join(),
                timeout=_FLUSH_TIMEOUT_SEC,
            )
        except TimeoutError:
            logger.warning("执行单元运行队列刷写超时。")

    async def stop_worker(self) -> None:
        task = self._worker_task
        if task is None:
            return
        await self.flush()
        self._worker_task = None
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _worker(self) -> None:
        while True:
            operation = await self._queue.get()
            try:
                if isinstance(operation, _StartOperation):
                    await self._write_start(operation.handle)
                else:
                    await self._write_finish(operation)
            except Exception:
                logger.exception(
                    "执行单元运行记录写入失败"
                )
            finally:
                self._queue.task_done()

    async def _write_start(
        self, handle: ExecutionRunHandle
    ) -> None:
        async with self._session_factory() as session:
            session.add(
                ExecutionRun(
                    id=handle.id,
                    unit_key=handle.profile.key,
                    unit_type=handle.profile.unit_type,
                    display_name=handle.profile.display_name,
                    trigger_source=handle.trigger_source,
                    status="RUNNING",
                    parent_run_id=handle.parent_run_id,
                    run_ref_type=handle.run_ref_type,
                    run_ref_id=handle.run_ref_id,
                    started_at=handle.started_at,
                    created_at=handle.started_at,
                )
            )
            await session.commit()

    async def _write_finish(
        self, operation: _FinishOperation
    ) -> None:
        async with self._session_factory() as session:
            row = await session.get(ExecutionRun, operation.run_id)
            if row is None or row.status != "RUNNING":
                return
            row.status = operation.status
            row.finished_at = operation.finished_at
            row.duration_ms = operation.duration_ms
            row.model_duration_ms = operation.model_duration_ms
            row.prompt_tokens = operation.prompt_tokens
            row.completion_tokens = operation.completion_tokens
            row.total_tokens = operation.total_tokens
            row.llm_calls = operation.llm_calls
            row.usage_missing = operation.usage_missing
            row.provider_id = operation.provider_id
            row.model_id = operation.model_id
            row.error_message = operation.error_message
            await session.commit()

    async def recover_interrupted(self) -> int:
        now = utcnow()
        async with self._session_factory() as session:
            result = await session.execute(
                update(ExecutionRun)
                .where(ExecutionRun.status == "RUNNING")
                .values(
                    status="FAILED",
                    finished_at=now,
                    error_message="进程重启，运行中断。",
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def purge_before(self, cutoff: datetime) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                delete(ExecutionRun).where(
                    ExecutionRun.started_at < cutoff
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def summary(self, days: int = 30) -> dict:
        days = max(1, min(int(days), 365))
        since = utcnow() - timedelta(days=days)
        finished = ("SUCCEEDED", "DEGRADED", "FAILED")
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(
                        ExecutionRun.unit_key,
                        func.count(ExecutionRun.id).label("runs"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status
                                    == "RUNNING",
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("running"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status
                                    == "SUCCEEDED",
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("succeeded"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status
                                    == "DEGRADED",
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("degraded"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status == "FAILED",
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("failed"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status
                                    == "CANCELLED",
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("cancelled"),
                        func.avg(
                            case(
                                (
                                    ExecutionRun.status.in_(finished),
                                    ExecutionRun.duration_ms,
                                ),
                                else_=None,
                            )
                        ).label("avg_duration"),
                        func.avg(
                            case(
                                (
                                    ExecutionRun.status.in_(finished),
                                    ExecutionRun.model_duration_ms,
                                ),
                                else_=None,
                            )
                        ).label("avg_model_duration"),
                        func.sum(
                            func.coalesce(
                                ExecutionRun.prompt_tokens, 0
                            )
                        ).label("prompt_tokens"),
                        func.sum(
                            func.coalesce(
                                ExecutionRun.completion_tokens, 0
                            )
                        ).label("completion_tokens"),
                        func.sum(
                            func.coalesce(
                                ExecutionRun.total_tokens, 0
                            )
                        ).label("total_tokens"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status
                                    == "SUCCEEDED",
                                    func.coalesce(
                                        ExecutionRun.total_tokens, 0
                                    ),
                                ),
                                else_=0,
                            )
                        ).label("succeeded_tokens"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.status == "FAILED",
                                    func.coalesce(
                                        ExecutionRun.total_tokens, 0
                                    ),
                                ),
                                else_=0,
                            )
                        ).label("failed_tokens"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.total_tokens.is_not(
                                        None
                                    ),
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("token_runs"),
                        func.sum(
                            case(
                                (
                                    ExecutionRun.usage_missing.is_(
                                        True
                                    ),
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("usage_missing_runs"),
                        func.max(ExecutionRun.started_at).label(
                            "last_run_at"
                        ),
                    )
                    .where(ExecutionRun.started_at >= since)
                    .group_by(ExecutionRun.unit_key)
                )
            ).all()
            failures = (
                await session.execute(
                    select(ExecutionRun)
                    .where(
                        ExecutionRun.started_at >= since,
                        ExecutionRun.status.in_(
                            ("FAILED", "DEGRADED")
                        ),
                    )
                    .order_by(
                        ExecutionRun.started_at.desc(),
                        ExecutionRun.id.desc(),
                    )
                    .limit(5)
                )
            ).scalars().all()

        by_key = {row.unit_key: row for row in rows}
        items: list[dict] = []
        total_runs = 0
        total_tokens = 0
        has_tokens = False
        total_missing = 0
        for profile in EXECUTION_UNITS:
            row = by_key.get(profile.key)
            runs = int(getattr(row, "runs", 0) or 0)
            running = int(getattr(row, "running", 0) or 0)
            succeeded = int(getattr(row, "succeeded", 0) or 0)
            degraded = int(getattr(row, "degraded", 0) or 0)
            failed = int(getattr(row, "failed", 0) or 0)
            cancelled = int(getattr(row, "cancelled", 0) or 0)
            token_runs = int(getattr(row, "token_runs", 0) or 0)
            usage_missing_runs = int(
                getattr(row, "usage_missing_runs", 0) or 0
            )
            finished_runs = succeeded + degraded + failed
            success_rate = (
                round(succeeded / finished_runs, 3)
                if finished_runs
                else None
            )
            unit_has_tokens = token_runs > 0
            prompt_tokens = (
                int(getattr(row, "prompt_tokens", 0) or 0)
                if unit_has_tokens
                else None
            )
            completion_tokens = (
                int(getattr(row, "completion_tokens", 0) or 0)
                if unit_has_tokens
                else None
            )
            unit_total_tokens = (
                int(getattr(row, "total_tokens", 0) or 0)
                if unit_has_tokens
                else None
            )
            succeeded_tokens = int(
                getattr(row, "succeeded_tokens", 0) or 0
            )
            failed_tokens = int(
                getattr(row, "failed_tokens", 0) or 0
            )
            avg_duration = getattr(row, "avg_duration", None)
            avg_model_duration = getattr(
                row, "avg_model_duration", None
            )
            last_run_at = getattr(row, "last_run_at", None)
            items.append(
                {
                    "unit_key": profile.key,
                    "display_name": profile.display_name,
                    "unit_type": profile.unit_type,
                    "group_label": profile.group_label,
                    "work_unit": profile.work_unit,
                    "role": profile.role,
                    "metrics_available": profile.metrics_available,
                    "runs": runs,
                    "running": running,
                    "succeeded": succeeded,
                    "degraded": degraded,
                    "failed": failed,
                    "cancelled": cancelled,
                    "success_rate": success_rate,
                    "avg_duration_ms": (
                        round(float(avg_duration), 1)
                        if avg_duration is not None
                        else None
                    ),
                    "avg_model_duration_ms": (
                        round(float(avg_model_duration), 1)
                        if avg_model_duration is not None
                        else None
                    ),
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": unit_total_tokens,
                    "tokens_per_run": (
                        round(unit_total_tokens / runs, 1)
                        if unit_total_tokens is not None and runs
                        else None
                    ),
                    "tokens_per_success": (
                        round(succeeded_tokens / succeeded, 1)
                        if unit_has_tokens and succeeded
                        else None
                    ),
                    "failed_tokens": (
                        failed_tokens if unit_has_tokens else None
                    ),
                    "token_runs": token_runs,
                    "usage_missing_runs": usage_missing_runs,
                    "last_run_at": (
                        last_run_at.isoformat()
                        if last_run_at is not None
                        else None
                    ),
                }
            )
            total_runs += runs
            total_missing += usage_missing_runs
            if unit_total_tokens is not None:
                has_tokens = True
                total_tokens += unit_total_tokens

        failure_items = [
            {
                "run_id": run.id,
                "unit_key": run.unit_key,
                "display_name": run.display_name,
                "unit_type": run.unit_type,
                "status": run.status,
                "started_at": (
                    run.started_at.isoformat()
                    if run.started_at is not None
                    else None
                ),
                "duration_ms": run.duration_ms,
                "error_message": run.error_message,
                "run_ref_type": run.run_ref_type,
                "run_ref_id": run.run_ref_id,
            }
            for run in failures
        ]
        return {
            "days": days,
            "since": since.isoformat(),
            "total_runs": total_runs,
            "total_tokens": total_tokens if has_tokens else None,
            "usage_missing_runs": total_missing,
            "items": items,
            "recent_failures": failure_items,
        }

    async def list_runs(
        self,
        *,
        unit_key: str | None = None,
        statuses: tuple[str, ...] = ("FAILED", "DEGRADED"),
        days: int = 30,
        limit: int = 20,
    ) -> dict:
        days = max(1, min(int(days), 365))
        limit = max(1, min(int(limit), 50))
        since = utcnow() - timedelta(days=days)
        async with self._session_factory() as session:
            stmt = select(ExecutionRun).where(
                ExecutionRun.started_at >= since
            )
            if unit_key:
                stmt = stmt.where(
                    ExecutionRun.unit_key == unit_key
                )
            if statuses:
                stmt = stmt.where(
                    ExecutionRun.status.in_(statuses)
                )
            stmt = stmt.order_by(
                ExecutionRun.started_at.desc(),
                ExecutionRun.id.desc(),
            ).limit(limit + 1)
            rows = (
                (await session.execute(stmt)).scalars().all()
            )
        truncated = len(rows) > limit
        visible = rows[:limit]
        return {
            "days": days,
            "since": since.isoformat(),
            "truncated": truncated,
            "items": [
                {
                    "run_id": run.id,
                    "unit_key": run.unit_key,
                    "display_name": run.display_name,
                    "unit_type": run.unit_type,
                    "status": run.status,
                    "started_at": (
                        run.started_at.isoformat()
                        if run.started_at is not None
                        else None
                    ),
                    "finished_at": (
                        run.finished_at.isoformat()
                        if run.finished_at is not None
                        else None
                    ),
                    "duration_ms": run.duration_ms,
                    "model_duration_ms": run.model_duration_ms,
                    "total_tokens": run.total_tokens,
                    "provider_id": run.provider_id,
                    "model_id": run.model_id,
                    "run_ref_type": run.run_ref_type,
                    "run_ref_id": run.run_ref_id,
                    "error_message": run.error_message,
                }
                for run in visible
            ],
        }


_current_run: ContextVar[ExecutionRunHandle | None] = ContextVar(
    "execution_run", default=None
)
_service: ExecutionRunService | None = None


def configure_execution_run_service(
    service: ExecutionRunService | None,
) -> None:
    global _service
    _service = service


def current_execution_run() -> ExecutionRunHandle | None:
    return _current_run.get()


def record_model_usage(
    usage: dict | None,
    *,
    provider_id: str | None,
    model_id: str | None,
    duration_ms: int,
) -> None:
    handle = _current_run.get()
    if handle is None:
        return
    try:
        handle.record_usage(
            usage,
            provider_id=provider_id,
            model_id=model_id,
            duration_ms=duration_ms,
        )
    except Exception:
        logger.exception("模型用量记录失败")


def mark_execution_degraded(message: str | None = None) -> None:
    handle = _current_run.get()
    if handle is not None:
        handle.mark_degraded(message)


def mark_execution_failed(message: str | None = None) -> None:
    handle = _current_run.get()
    if handle is not None:
        handle.mark_failed(message)


def mark_execution_cancelled(message: str | None = None) -> None:
    handle = _current_run.get()
    if handle is not None:
        handle.mark_cancelled(message)


def apply_execution_job_status(status: str | None) -> None:
    handle = _current_run.get()
    if handle is None or not status:
        return
    if status == "FAILED":
        handle.mark_failed("后台任务失败。")
    elif status in {"CANCELLED", "SKIPPED"}:
        handle.mark_cancelled("后台任务已取消。")


@asynccontextmanager
async def track_execution_unit(
    unit_key: str,
    *,
    trigger_source: str = "EVENT",
    run_ref_type: str | None = None,
    run_ref_id: str | None = None,
) -> AsyncIterator[ExecutionRunHandle | _NoopExecutionRun]:
    service = _service
    parent = _current_run.get()
    parent_id = parent.id if parent is not None else None
    if service is None:
        yield _NoopExecutionRun()
        return
    try:
        handle = service.create_handle(
            unit_key,
            trigger_source=trigger_source,
            parent_run_id=parent_id,
            run_ref_type=run_ref_type,
            run_ref_id=run_ref_id,
        )
    except Exception:
        logger.exception(
            "执行单元运行记录创建失败 unit=%s", unit_key
        )
        yield _NoopExecutionRun()
        return

    token = _current_run.set(handle)
    try:
        yield handle
    except asyncio.CancelledError:
        handle.mark_cancelled("运行被取消。")
        raise
    except Exception as exc:
        handle.mark_failed(
            sanitize_message(str(exc) or exc.__class__.__name__)
        )
        raise
    finally:
        _current_run.reset(token)
        try:
            service.finish_handle(handle)
        except Exception:
            logger.exception(
                "执行单元运行记录入队失败 unit=%s run=%s",
                unit_key,
                handle.id,
            )
