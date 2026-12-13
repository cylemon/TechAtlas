from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    EvidenceLink,
    ExecutionRun,
    Source,
    SourceDomainProcessing,
    SourceDomainRoute,
    SourceMention,
)
from app.errors import ConflictError, NotFoundError
from app.workflows.extraction import MAX_ATTEMPTS

logger = logging.getLogger("techatlas.retention")

SOURCE_NOT_FOUND = 40407
SOURCE_HAS_EVIDENCE = 40906

# A pending/running extraction still needs the excerpt. A failed row with
# retries left is also retryable, so its excerpt stays. Once the automatic
# retry budget is exhausted the row is only a tombstone: the excerpt follows
# the normal 30-day window instead of being pinned forever.


def _json_string_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str)]


def _candidate_source_ids(rows: list[str | None]) -> set[str]:
    source_ids: set[str] = set()
    for raw in rows:
        source_ids.update(_json_string_list(raw))
    return source_ids


class RetentionService:
    """Toggle source favourites and purge low-value excerpt caches."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._retention_days = max(0, settings.retention_excerpt_days)
        self._execution_run_retention_days = max(
            0, settings.execution_run_retention_days
        )
        self._route_retention_days = max(
            0, settings.source_route_retention_days
        )
        self._mention_retention_days = max(
            0, settings.source_mention_retention_days
        )
        self._batch_size = max(
            1, settings.retention_cleanup_batch_size
        )

    async def set_favorite(
        self, source_id: str, saved: bool
    ) -> dict:
        async with self._session_factory() as session:
            source = await session.get(Source, source_id)
            if source is None:
                raise NotFoundError(
                    "信源记录不存在或已被删除。",
                    code=SOURCE_NOT_FOUND,
                )
            source.saved_by_user = saved
            await session.commit()
            return {
                "source_id": source.id,
                "saved_by_user": bool(source.saved_by_user),
                "retention_state": source.retention_state,
            }

    async def delete_source(self, source_id: str) -> dict:
        """Delete a source index only when no evidence chain references it.

        Explicit deletion is intentionally narrow: an evidence-bearing source
        must be handled at the graph node/relation level first. Candidate
        support references are cleaned up so the observation pool never keeps
        dangling source IDs; processing rows cascade with the FK.
        """
        async with self._session_factory() as session:
            source = await session.get(Source, source_id)
            if source is None:
                raise NotFoundError(
                    "信源记录不存在或已被删除。",
                    code=SOURCE_NOT_FOUND,
                )
            evidence_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(EvidenceLink)
                    .where(EvidenceLink.source_id == source_id)
                )
                or 0
            )
            if evidence_count:
                raise ConflictError(
                    "该信源仍被图谱证据引用，请先处理关联节点或关系。",
                    code=SOURCE_HAS_EVIDENCE,
                    data={"source_id": source_id},
                )
            processing_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(SourceDomainProcessing)
                    .where(
                        SourceDomainProcessing.evidence_source_id
                        == source_id
                    )
                )
                or 0
            )
            cleaned_candidates = 0
            candidates = (
                (await session.execute(select(CandidateDomainPool)))
                .scalars()
                .all()
            )
            for candidate in candidates:
                source_ids = _json_string_list(
                    candidate.supporting_source_ids_json
                )
                if source_id not in source_ids:
                    continue
                remaining = list(
                    dict.fromkeys(
                        item
                        for item in source_ids
                        if item != source_id
                    )
                )
                candidate.supporting_source_ids_json = json.dumps(
                    remaining, ensure_ascii=False
                )
                candidate.supporting_source_count = len(remaining)
                cleaned_candidates += 1
            await session.delete(source)
            await session.commit()
        return {
            "source_id": source_id,
            "deleted": True,
            "deleted_processing_count": processing_count,
            "candidate_reference_count": cleaned_candidates,
        }

    async def purge_expired(
        self, *, now: datetime | None = None
    ) -> dict:
        """Clear expired excerpts that have no evidence/candidate value.

        The ``sources`` row, processing ledger and evidence quotes are never
        removed; only the ``raw_excerpt`` cache is cleared.
        """
        current = now or utcnow()
        cutoff = current - timedelta(days=self._retention_days)

        async with self._session_factory() as session:
            candidate_rows = (
                (
                    await session.execute(
                        select(
                            CandidateDomainPool.supporting_source_ids_json
                        )
                    )
                )
                .scalars()
                .all()
            )
            candidate_source_ids = _candidate_source_ids(
                list(candidate_rows)
            )

            has_evidence = (
                select(EvidenceLink.id)
                .where(EvidenceLink.source_id == Source.id)
                .exists()
            )
            has_unfinished_processing = (
                select(SourceDomainProcessing.evidence_source_id)
                .where(
                    SourceDomainProcessing.evidence_source_id
                    == Source.id,
                    or_(
                        SourceDomainProcessing.status.in_(
                            ("PENDING", "RUNNING")
                        ),
                        and_(
                            SourceDomainProcessing.status == "FAILED",
                            SourceDomainProcessing.attempts
                            < MAX_ATTEMPTS,
                        ),
                    ),
                )
                .exists()
            )

            stmt = (
                select(Source)
                .where(
                    Source.raw_excerpt.is_not(None),
                    Source.raw_excerpt != "",
                    Source.retention_state == "ACTIVE",
                    Source.saved_by_user.is_(False),
                    Source.fetched_at <= cutoff,
                    ~has_evidence,
                    ~has_unfinished_processing,
                )
                .order_by(Source.fetched_at, Source.id)
                .limit(self._batch_size)
            )
            if candidate_source_ids:
                stmt = stmt.where(
                    Source.id.not_in(sorted(candidate_source_ids))
                )

            sources = (
                (await session.execute(stmt)).scalars().all()
            )
            for source in sources:
                source.raw_excerpt = None
                source.retention_state = "EXCERPT_PURGED"
                source.excerpt_purged_at = current
            run_cutoff = current - timedelta(
                days=self._execution_run_retention_days
            )
            run_result = await session.execute(
                delete(ExecutionRun).where(
                    ExecutionRun.started_at < run_cutoff
                )
            )
            purged_runs = int(run_result.rowcount or 0)
            route_cutoff = current - timedelta(
                days=self._route_retention_days
            )
            route_result = await session.execute(
                delete(SourceDomainRoute).where(
                    SourceDomainRoute.created_at < route_cutoff
                )
            )
            purged_routes = int(route_result.rowcount or 0)
            mention_cutoff = current - timedelta(
                days=self._mention_retention_days
            )
            mention_result = await session.execute(
                delete(SourceMention).where(
                    SourceMention.last_seen_at < mention_cutoff
                )
            )
            purged_mentions = int(
                mention_result.rowcount or 0
            )
            await session.commit()

        if sources:
            logger.info(
                "留存清理完成 purged=%s cutoff=%s",
                len(sources),
                cutoff.isoformat(),
            )
        return {
            "purged": len(sources),
            "retention_days": self._retention_days,
            "purged_execution_runs": purged_runs,
            "execution_run_retention_days": (
                self._execution_run_retention_days
            ),
            "purged_source_routes": purged_routes,
            "source_route_retention_days": (
                self._route_retention_days
            ),
            "purged_source_mentions": purged_mentions,
            "source_mention_retention_days": (
                self._mention_retention_days
            ),
            "cutoff": cutoff.isoformat(),
            "candidate_source_count": len(candidate_source_ids),
        }


class RetentionScheduler:
    """Periodically clear expired excerpts in the background."""

    def __init__(
        self,
        service: RetentionService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-retention-scheduler"
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        return await self._service.purge_expired()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval_sec)
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("留存清理调度器运行失败")
