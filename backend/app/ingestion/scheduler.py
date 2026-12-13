from __future__ import annotations

import asyncio
import logging

from app.ingestion.service import DataSourceService

logger = logging.getLogger("techatlas.ingestion.scheduler")


class SourceScheduler:
    """Periodically creates and executes due ingestion jobs.

    The scheduler intentionally runs on the same event loop as the API and
    shares one ``DataSourceService`` instance with it, so in-process task
    tracking prevents overlapping scheduler ticks from running the same job
    twice.
    """

    def __init__(
        self,
        service: DataSourceService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-source-scheduler"
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        return await self._service.run_due_sources()

    async def _loop(self) -> None:
        # Resume queued/recovered jobs promptly after startup.
        try:
            await self.run_once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the scheduler alive
            logger.exception("数据信源调度器首次运行失败")
        while True:
            try:
                await asyncio.sleep(self._interval_sec)
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                logger.exception("数据信源调度器运行失败")
