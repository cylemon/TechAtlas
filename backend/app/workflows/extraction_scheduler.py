from __future__ import annotations

import asyncio
import logging

from app.workflows.extraction import ExtractionService

logger = logging.getLogger("techatlas.extraction.scheduler")


class ExtractionScheduler:
    """Periodically consume pending ``source_domain_processing`` rows.

    The loop waits one interval before its first tick so startup is not
    blocked by model calls; restart recovery already moved interrupted rows
    back to ``PENDING``.
    """

    def __init__(
        self,
        service: ExtractionService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-extraction-scheduler"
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
                        "抽取调度完成 processed=%s done=%s skipped=%s "
                        "failed=%s",
                        summary.get("processed"),
                        summary.get("done"),
                        summary.get("skipped"),
                        summary.get("failed"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                logger.exception("抽取调度器运行失败")
