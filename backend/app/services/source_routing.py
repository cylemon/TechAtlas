"""Deterministic routing for the full-library fallback pool.

The pool fetches sources that are not bound to any active domain. Every record
is scored against active domain charters; shadow mode records the decision in
``source_domain_routes`` without creating processing rows or briefing entries.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import (
    DataSource,
    SeedDomain,
    Source,
    SourceDomainProcessing,
    SourceDomainRoute,
    SourceDomainStats,
)
from app.services.source_registry import suggestion_key
from app.services.source_rejections import rejection_keys
from app.source_categories import normalize_required_categories

AppendNews = Callable[[str, Source], Awaitable[None]]

MIN_KEYWORD_TERMS = 3


def _route_id() -> str:
    return f"srt_{uuid.uuid4().hex[:12]}"


def _json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _domain_terms(domain: SeedDomain) -> list[str]:
    values = [
        *_json_list(domain.keywords_json),
        *_json_list(domain.aliases_json),
        *_json_list(domain.scope_includes_json),
    ]
    terms: list[str] = []
    seen: set[str] = set()
    for raw in values:
        text = " ".join(str(raw).split()).strip()
        key = text.casefold()
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        terms.append(text)
    return terms


def keyword_hits(text: str, terms: list[str]) -> int:
    haystack = " ".join(str(text).split()).casefold()
    if not haystack:
        return 0
    return sum(
        1
        for term in terms
        if len(term) >= 2 and term.casefold() in haystack
    )


def score_record(
    record: Source,
    data_source: DataSource,
    domain: SeedDomain,
    now: datetime,
) -> tuple[float, dict]:
    required = set(
        normalize_required_categories(
            _json_list(domain.required_categories_json)
        )
    )
    category = str(data_source.source_category or "MEDIA").upper()
    category_match = 1.0 if category in required else 0.2
    terms = _domain_terms(domain)
    hits = keyword_hits(
        f"{record.title or ''} {record.raw_excerpt or ''}", terms
    )
    keyword_score = min(1.0, hits / MIN_KEYWORD_TERMS)
    published = record.published_at or record.fetched_at or now
    recency_score = (
        1.0
        if now - published <= timedelta(hours=48)
        else 0.5
    )
    score = (
        0.45 * category_match
        + 0.45 * keyword_score
        + 0.10 * recency_score
    )
    return score, {
        "category": category,
        "category_match": category_match,
        "keyword_hits": hits,
        "keyword_score": round(keyword_score, 4),
        "recency_score": recency_score,
        "terms": terms[:20],
    }


@dataclass(frozen=True)
class RouteRecord:
    record: Source
    created: bool
    content_changed: bool


class SourceRoutingService:
    """Score pool records against active domain charters."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def route_batch(
        self,
        session: AsyncSession,
        *,
        records: list[RouteRecord],
        data_source: DataSource,
        domains: list[SeedDomain],
        now: datetime,
        append_news: AppendNews,
    ) -> list[dict]:
        if not records or not domains:
            return []
        if not self._settings.source_pool_enabled:
            return []
        shadow = bool(self._settings.source_pool_shadow_mode)
        max_per_day = max(
            0,
            int(
                self._settings
                .source_pool_max_candidates_per_domain_per_day
            ),
        )
        min_score = float(
            self._settings.source_pool_min_route_score
        )
        max_age_days = max(
            0, int(self._settings.source_pool_max_item_age_days)
        )
        day_start = now.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        decisions: list[dict] = []
        for domain in domains:
            if not domain.is_active:
                continue
            rejected = await rejection_keys(
                session,
                domain_id=domain.id,
                domain=domain,
            )
            if (
                data_source.id in rejected
                or suggestion_key(
                    data_source.adapter_type,
                    data_source.endpoint_or_query,
                )
                in rejected
            ):
                continue
            baseline_exists = await session.scalar(
                select(SourceDomainRoute.id)
                .where(
                    SourceDomainRoute.domain_id == domain.id,
                    SourceDomainRoute.data_source_id
                    == data_source.id,
                )
                .limit(1)
            )
            if baseline_exists is None:
                for item in records:
                    session.add(
                        SourceDomainRoute(
                            id=_route_id(),
                            evidence_source_id=item.record.id,
                            domain_id=domain.id,
                            data_source_id=data_source.id,
                            route_origin="BASELINE",
                            score=0.0,
                            reason_json=json.dumps(
                                {"baseline": True},
                                ensure_ascii=False,
                            ),
                            selected=False,
                            created_at=now,
                        )
                    )
                decisions.append(
                    {
                        "domain_id": domain.id,
                        "selected": False,
                        "score": 0.0,
                        "reason": "BASELINE",
                    }
                )
                continue

            used = int(
                await session.scalar(
                    select(func.count())
                    .select_from(SourceDomainRoute)
                    .where(
                        SourceDomainRoute.domain_id == domain.id,
                        SourceDomainRoute.route_origin == "POOL",
                        SourceDomainRoute.created_at >= day_start,
                    )
                )
                or 0
            )
            for item in records:
                if not item.created and not item.content_changed:
                    continue
                published = (
                    item.record.published_at
                    or item.record.fetched_at
                    or now
                )
                if (
                    max_age_days > 0
                    and published
                    < now - timedelta(days=max_age_days)
                ):
                    continue
                score, reason = score_record(
                    item.record, data_source, domain, now
                )
                if score < min_score:
                    continue
                if max_per_day > 0 and used >= max_per_day:
                    break
                selected = not shadow
                reason["shadow"] = shadow
                reason["score"] = round(score, 4)
                session.add(
                    SourceDomainRoute(
                        id=_route_id(),
                        evidence_source_id=item.record.id,
                        domain_id=domain.id,
                        data_source_id=data_source.id,
                        route_origin="POOL",
                        score=score,
                        reason_json=json.dumps(
                            reason, ensure_ascii=False
                        ),
                        selected=selected,
                        created_at=now,
                    )
                )
                used += 1
                await self._bump_routed(
                    session, domain.id, data_source.id, now
                )
                decisions.append(
                    {
                        "domain_id": domain.id,
                        "selected": selected,
                        "score": round(score, 4),
                        "reason": reason,
                    }
                )
                if not selected:
                    continue
                processing = await session.get(
                    SourceDomainProcessing,
                    (item.record.id, domain.id),
                )
                if processing is not None:
                    continue
                session.add(
                    SourceDomainProcessing(
                        evidence_source_id=item.record.id,
                        domain_id=domain.id,
                        status="PENDING",
                        attempts=0,
                        route_origin="POOL",
                    )
                )
                await append_news(domain.id, item.record)
        return decisions

    async def _bump_routed(
        self,
        session: AsyncSession,
        domain_id: str,
        data_source_id: str,
        now: datetime,
    ) -> None:
        stats = await session.get(
            SourceDomainStats, (domain_id, data_source_id)
        )
        if stats is None:
            stats = SourceDomainStats(
                domain_id=domain_id,
                data_source_id=data_source_id,
            )
            session.add(stats)
        stats.routed_count = int(stats.routed_count or 0) + 1
        stats.last_routed_at = now
