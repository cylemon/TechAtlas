from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from app.db.base import utcnow
from app.services.briefing_entries import BriefingEntryService

logger = logging.getLogger("techatlas.briefing.scheduler")


class BriefingScheduler:
    """Close due editions and reconcile missed entries.

    There is no per-item job: entries are appended by their source events.
    The scheduler only performs deterministic maintenance.
    """

    def __init__(
        self,
        service: BriefingEntryService,
        interval_sec: float,
        reconcile_interval_sec: float = 300.0,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._reconcile_interval_sec = max(
            self._interval_sec, reconcile_interval_sec
        )
        self._task: asyncio.Task[None] | None = None
        self._last_reconcile: datetime | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-briefing-scheduler"
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        closed = await self._service.close_due_editions()
        summary = {
            "closed": closed,
            "reconciled": False,
            "entries": 0,
            "failed": 0,
        }
        now = utcnow()
        if (
            self._last_reconcile is None
            or (now - self._last_reconcile).total_seconds()
            >= self._reconcile_interval_sec
        ):
            self._last_reconcile = now
            result = await self._service.reconcile()
            summary["reconciled"] = True
            summary["entries"] = int(
                result.get("entries") or 0
            )
            summary["failed"] = int(result.get("failed") or 0)
        return summary

    async def _loop(self) -> None:
        while True:
            try:
                summary = await self.run_once()
                if summary.get("entries") or summary.get("closed"):
                    logger.info(
                        "简报维护完成 closed=%s entries=%s failed=%s",
                        summary.get("closed"),
                        summary.get("entries"),
                        summary.get("failed"),
                    )
                await asyncio.sleep(self._interval_sec)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                logger.exception("简报维护调度器运行失败")
                await asyncio.sleep(self._interval_sec)
