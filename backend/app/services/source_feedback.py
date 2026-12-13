"""Value feedback from briefing entries back to their data sources."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.db.models import (
    DomainSource,
    SourceDomainStats,
)


async def record_briefing_hit(
    session: AsyncSession,
    *,
    domain_id: str,
    data_source_id: str,
    occurred_at: datetime | None = None,
) -> None:
    """Increment the value counters for one data source in one domain.

    Core bindings update ``domain_sources`` so the existing audit/UI keep
    working. Pool routes have no binding and only update the stats table.
    """
    if not domain_id or not data_source_id:
        return
    when = occurred_at or utcnow()
    stats = await session.get(
        SourceDomainStats, (domain_id, data_source_id)
    )
    if stats is None:
        stats = SourceDomainStats(
            domain_id=domain_id,
            data_source_id=data_source_id,
        )
        session.add(stats)
    stats.briefing_hit_count = int(
        stats.briefing_hit_count or 0
    ) + 1
    stats.last_briefing_hit_at = when

    binding = await session.get(
        DomainSource, (domain_id, data_source_id)
    )
    if binding is None:
        return
    binding.briefing_hit_count = int(
        binding.briefing_hit_count or 0
    ) + 1
    binding.last_briefing_hit_at = when


def entry_data_source_ids(payload: dict) -> list[str]:
    """Return explicit data-source ids carried by a briefing payload."""
    raw = payload.get("data_source_id")
    return [str(raw)] if raw else []


def entry_source_ids(
    payload: dict, citation: str | None
) -> list[str]:
    """Return evidence-source ids that must be resolved to a channel."""
    values: set[str] = set()
    raw_source = payload.get("source_id")
    if raw_source:
        values.add(str(raw_source))
    citations = []
    if citation:
        citations.append(citation)
    raw_sources = payload.get("sources")
    if isinstance(raw_sources, list):
        citations.extend(str(item) for item in raw_sources)
    for item in citations:
        if item.startswith("source:"):
            values.add(item.split(":", 1)[1])
    return sorted(item for item in values if item)
