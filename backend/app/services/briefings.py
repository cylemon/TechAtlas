from __future__ import annotations

import json
from datetime import (
    UTC,
    date,
    datetime,
    time,
    timedelta,
    timezone,
)
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    Briefing,
    BriefingEntry,
    CandidateDomainPool,
    SeedDomain,
)
from app.errors import NotFoundError, ValidationError
from app.services.briefing_kinds import (
    SYSTEM_CHANGE_KINDS,
    TECH_KINDS,
)
from app.services.configs import read_source_bool

BRIEFING_NOT_FOUND = 40404
BRIEFING_CURSOR_INVALID = 42206

SECTION_TITLES = {
    "news_scan": "最新扫描资讯",
    "core_progress": "核心进展与范式演进",
    "cross_domain": "跨界机会与候选领域",
    "optional_commentary": "解读",
}

SECTION_FACTUALITY = {
    "news_scan": "UNVERIFIED",
    "core_progress": "VERIFIED",
    "cross_domain": "CANDIDATE",
}

SECTION_KINDS = {
    "news_scan": ("NEWS",),
    "core_progress": ("VERIFIED_FACT",),
    "cross_domain": ("CANDIDATE",),
}


def _json_loads(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _clip(value: object, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def day_start(day: date) -> datetime:
    """UTC-naive midnight for a calendar date (legacy helper)."""

    return datetime.combine(day, time.min)


def _load_timezone(name: str):
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - Windows may lack tzdata
        if name in {"Asia/Shanghai", "PRC"}:
            return timezone(timedelta(hours=8))
        return timezone.utc


def _digest_items(
    briefing: Briefing,
    entry_kinds: dict[str, str] | None = None,
) -> list[dict]:
    def _keep(item: dict) -> bool:
        if not str(item.get("text") or "").strip():
            return False
        kind = item.get("kind")
        if not kind and entry_kinds is not None:
            kind = entry_kinds.get(str(item.get("entry_id") or ""))
        return not kind or kind in TECH_KINDS

    def _payload(item: dict) -> dict:
        return {
            "entry_id": str(item.get("entry_id") or ""),
            "text": _clip(item.get("text"), 600),
            "domain_id": str(
                item.get("domain_id") or briefing.domain_id
            ),
            "evidence_count": max(
                0, int(item.get("evidence_count") or 0)
            ),
        }

    raw = _json_list(briefing.digest_json)
    if raw:
        return [
            _payload(item)
            for item in raw[:5]
            if isinstance(item, dict) and _keep(item)
        ]
    # Legacy fallback for databases that have not been backfilled yet.
    content = _json_loads(briefing.content_json)
    legacy = content.get("digest")
    if not isinstance(legacy, list):
        return []
    return [
        _payload(item)
        for item in legacy[:5]
        if isinstance(item, dict) and _keep(item)
    ]


def _entry_item(entry: BriefingEntry, citation_index: dict) -> dict:
    payload = _json_loads(entry.payload_json)
    item = {
        "text": entry.text,
        "citation": entry.citation or "",
        "entry_id": entry.id,
        "kind": entry.kind,
        "factuality": entry.factuality,
        "status": entry.status,
        "occurred_at": _iso(entry.occurred_at),
        "created_at": _iso(entry.created_at),
        "event_key": entry.event_key,
        "resonance_count": int(entry.resonance_count or 0),
        "resonance_level": entry.resonance_level or "NORMAL",
    }
    if payload:
        item["payload"] = payload
    return item


def _section_from_entries(
    key: str,
    entries: list[BriefingEntry],
    citation_index: dict,
    *,
    include_patch_news: bool = False,
) -> dict:
    kinds = SECTION_KINDS[key]
    visible_entries: list[BriefingEntry] = []
    for entry in entries:
        if entry.kind not in kinds or entry.status != "ACTIVE":
            continue
        if key == "news_scan" and not include_patch_news:
            payload = _json_loads(entry.payload_json)
            if payload.get("release_level") == "PATCH":
                continue
        visible_entries.append(entry)
    items = [
        _entry_item(entry, citation_index)
        for entry in visible_entries
    ]
    citations: list[str] = []
    for entry in visible_entries:
        if (
            entry.citation
            and entry.citation in citation_index
            and entry.citation not in citations
        ):
            citations.append(entry.citation)
        payload = _json_loads(entry.payload_json)
        sources = payload.get("sources")
        if not isinstance(sources, list):
            continue
        for citation in sources:
            if (
                isinstance(citation, str)
                and citation in citation_index
                and citation not in citations
            ):
                citations.append(citation)
    return {
        "title": SECTION_TITLES[key],
        "summary": "",
        "factuality": SECTION_FACTUALITY[key],
        "items": items,
        "citations": citations,
    }


def _legacy_section(content: dict, key: str) -> dict:
    raw = content.get(key)
    data = raw if isinstance(raw, dict) else {}
    items = []
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        text = _clip(item.get("text"), 800)
        if not text:
            continue
        items.append(
            {
                "text": text,
                "citation": str(item.get("citation") or ""),
            }
        )
    citations = [
        citation
        for citation in (data.get("citations") or [])
        if isinstance(citation, str)
    ]
    return {
        "title": data.get("title") or SECTION_TITLES.get(key, key),
        "summary": _clip(data.get("summary"), 800),
        "factuality": data.get("factuality")
        or SECTION_FACTUALITY.get(key),
        "items": items,
        "citations": citations,
    }


def _optional_commentary(
    briefing: Briefing, content: dict
) -> dict | None:
    raw = briefing.optional_commentary_json
    data = None
    if raw:
        parsed = _json_loads(raw)
        if parsed:
            data = parsed
    if data is None:
        legacy = content.get("optional_commentary")
        if isinstance(legacy, dict) and legacy:
            data = legacy
    if not isinstance(data, dict):
        return None
    section = _legacy_section(
        {"optional_commentary": data}, "optional_commentary"
    )
    if not section["summary"] and not section["items"]:
        return None
    return section


def _briefing_meta(briefing: Briefing, content: dict) -> dict:
    meta = _json_loads(briefing.meta_json)
    if not meta:
        legacy = content.get("meta")
        if isinstance(legacy, dict):
            meta = legacy
    return meta


def _citation_index(briefing: Briefing, content: dict) -> dict:
    index = _json_loads(briefing.citation_index_json)
    if index:
        return index
    legacy = content.get("citation_index")
    return legacy if isinstance(legacy, dict) else {}


def _tech_entry_exists():
    return (
        select(BriefingEntry.id)
        .where(
            BriefingEntry.briefing_id == Briefing.id,
            BriefingEntry.kind.in_(TECH_KINDS),
        )
        .exists()
    )


def _summary_payload(
    briefing: Briefing,
    domain_name: str | None,
    entry_count: int,
    *,
    tech_entry_count: int = 0,
    system_entry_count: int = 0,
    entry_kinds: dict[str, str] | None = None,
) -> dict:
    return {
        "briefing_id": briefing.id,
        "domain_id": briefing.domain_id,
        "domain_name": domain_name,
        "briefing_date": briefing.briefing_date.isoformat(),
        "period_start": briefing.period_start.isoformat(),
        "period_end": briefing.period_end.isoformat(),
        "status": briefing.status,
        "title": briefing.title,
        "digest": _digest_items(briefing, entry_kinds),
        "entry_count": int(entry_count),
        "tech_entry_count": int(tech_entry_count),
        "system_entry_count": int(system_entry_count),
        "created_at": _iso(briefing.created_at),
        "updated_at": _iso(briefing.updated_at),
        "digest_updated_at": _iso(briefing.digest_updated_at),
        "closed_at": _iso(briefing.closed_at),
    }


def _entry_payload(
    entry: BriefingEntry,
    *,
    accent_color: str | None = None,
    subject_domain_name: str | None = None,
) -> dict:
    return {
        "entry_id": entry.id,
        "seq": entry.seq,
        "kind": entry.kind,
        "factuality": entry.factuality,
        "title": entry.title,
        "text": entry.text,
        "citation": entry.citation,
        "target_type": entry.target_type,
        "target_id": entry.target_id,
        "occurred_at": _iso(entry.occurred_at),
        "created_at": _iso(entry.created_at),
        "status": entry.status,
        "generated_by_model": entry.generated_by_model,
        "event_key": entry.event_key,
        "resonance_count": int(entry.resonance_count or 0),
        "resonance_level": entry.resonance_level or "NORMAL",
        "accent_color": accent_color,
        "subject_domain_name": subject_domain_name,
        "payload": _json_loads(entry.payload_json),
    }


async def _entry_color_meta(
    session: AsyncSession,
    briefing: Briefing,
    entries: list[BriefingEntry],
) -> dict[str, dict]:
    """Resolve the subject domain and palette color for each entry.

    NEWS / VERIFIED_FACT entries belong to the briefing's seed domain.
    CANDIDATE entries belong to the candidate domain referenced by
    ``target_id``; promoted candidates keep their original color.
    """

    domain_row = (
        await session.execute(
            select(SeedDomain.name, SeedDomain.accent_color).where(
                SeedDomain.id == briefing.domain_id
            )
        )
    ).first()
    domain_name = domain_row[0] if domain_row else None
    domain_color = domain_row[1] if domain_row else None

    candidate_ids = sorted(
        {
            entry.target_id
            for entry in entries
            if entry.kind == "CANDIDATE"
            and entry.target_type == "CANDIDATE"
            and entry.target_id
        }
    )
    candidate_rows = []
    if candidate_ids:
        candidate_rows = (
            await session.execute(
                select(
                    CandidateDomainPool.id,
                    CandidateDomainPool.candidate_name,
                    CandidateDomainPool.accent_color,
                    CandidateDomainPool.promoted_domain_id,
                ).where(
                    CandidateDomainPool.id.in_(candidate_ids)
                )
            )
        ).all()
    candidate_map = {
        row[0]: row for row in candidate_rows
    }

    promoted_ids = {
        row[3]
        for row in candidate_rows
        if not row[2] and row[3]
    }
    promoted_colors: dict[str, str | None] = {}
    if promoted_ids:
        promoted_colors = dict(
            (
                await session.execute(
                    select(
                        SeedDomain.id, SeedDomain.accent_color
                    ).where(SeedDomain.id.in_(promoted_ids))
                )
            ).all()
        )

    meta: dict[str, dict] = {}
    for entry in entries:
        accent_color = domain_color
        subject_domain_name = domain_name
        if (
            entry.kind == "CANDIDATE"
            and entry.target_type == "CANDIDATE"
            and entry.target_id
        ):
            candidate = candidate_map.get(entry.target_id)
            if candidate is not None:
                accent_color = (
                    candidate[2]
                    or promoted_colors.get(candidate[3])
                    or domain_color
                )
                subject_domain_name = candidate[1]
        meta[entry.id] = {
            "accent_color": accent_color,
            "subject_domain_name": subject_domain_name,
        }
    return meta


def _entries_payload(
    entries: list[BriefingEntry],
    *,
    next_seq: int,
    has_more: bool,
    entry_meta: dict[str, dict] | None = None,
) -> dict:
    meta = entry_meta or {}
    return {
        "entries": [
            _entry_payload(entry, **meta.get(entry.id, {}))
            for entry in entries
        ],
        "next_seq": int(next_seq),
        "has_more": bool(has_more),
    }


class BriefingQueryService:
    """Read briefing editions and append-only entries."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._tz = _load_timezone(settings.briefing_timezone)

    @property
    def timezone(self) -> str:
        return self._settings.briefing_timezone

    def today_iso(self) -> str:
        return self._today().isoformat()

    def _today(self) -> date:
        return datetime.now(UTC).astimezone(self._tz).date()

    async def _get_domain(self, domain_id: str) -> SeedDomain:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise NotFoundError(
                    "领域不存在或已被删除。", code=40403
                )
            return domain

    async def list_briefings(
        self, *, domain_id: str | None = None, limit: int = 20
    ) -> list[dict]:
        if domain_id:
            await self._get_domain(domain_id)
        count_subquery = (
            select(
                BriefingEntry.briefing_id.label("briefing_id"),
                func.count(BriefingEntry.id).label("entry_count"),
                func.sum(
                    case(
                        (BriefingEntry.kind.in_(TECH_KINDS), 1),
                        else_=0,
                    )
                ).label("tech_entry_count"),
                func.sum(
                    case(
                        (
                            BriefingEntry.kind.in_(
                                SYSTEM_CHANGE_KINDS
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ).label("system_entry_count"),
            )
            .group_by(BriefingEntry.briefing_id)
            .subquery()
        )
        async with self._session_factory() as session:
            stmt = (
                select(
                    Briefing,
                    SeedDomain.name,
                    func.coalesce(
                        count_subquery.c.entry_count, 0
                    ).label("entry_count"),
                    func.coalesce(
                        count_subquery.c.tech_entry_count, 0
                    ).label("tech_entry_count"),
                    func.coalesce(
                        count_subquery.c.system_entry_count, 0
                    ).label("system_entry_count"),
                )
                .join(
                    SeedDomain,
                    SeedDomain.id == Briefing.domain_id,
                )
                .outerjoin(
                    count_subquery,
                    count_subquery.c.briefing_id == Briefing.id,
                )
                .where(
                    func.coalesce(
                        count_subquery.c.tech_entry_count, 0
                    )
                    > 0
                )
                .order_by(
                    Briefing.briefing_date.desc(),
                    Briefing.created_at.desc(),
                )
                .limit(limit)
            )
            if domain_id:
                stmt = stmt.where(Briefing.domain_id == domain_id)
            rows = (await session.execute(stmt)).all()
        return [
            _summary_payload(
                briefing,
                domain_name,
                entry_count,
                tech_entry_count=tech_entry_count,
                system_entry_count=system_entry_count,
            )
            for (
                briefing,
                domain_name,
                entry_count,
                tech_entry_count,
                system_entry_count,
            ) in rows
        ]

    async def latest(self, domain_id: str) -> dict | None:
        await self._get_domain(domain_id)
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    select(Briefing, SeedDomain.name)
                    .join(
                        SeedDomain,
                        SeedDomain.id == Briefing.domain_id,
                    )
                    .where(
                        Briefing.domain_id == domain_id,
                        _tech_entry_exists(),
                    )
                    .order_by(
                        Briefing.briefing_date.desc(),
                        Briefing.created_at.desc(),
                    )
                    .limit(1)
                )
            ).first()
            if row is None:
                return None
            briefing, domain_name = row
            return await self._detail_payload(
                session, briefing, domain_name
            )

    async def current(self, domain_id: str) -> dict | None:
        await self._get_domain(domain_id)
        today = self._today()
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    select(Briefing, SeedDomain.name)
                    .join(
                        SeedDomain,
                        SeedDomain.id == Briefing.domain_id,
                    )
                    .where(
                        Briefing.domain_id == domain_id,
                        Briefing.briefing_date == today,
                        _tech_entry_exists(),
                    )
                )
            ).first()
            if row is None:
                return None
            briefing, domain_name = row
            return await self._detail_payload(
                session, briefing, domain_name
            )

    async def get_briefing(
        self,
        briefing_id: str,
        *,
        after_seq: int = 0,
        limit: int = 50,
    ) -> dict:
        if after_seq < 0:
            raise ValidationError(
                "简报游标无效。", code=BRIEFING_CURSOR_INVALID
            )
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    select(Briefing, SeedDomain.name)
                    .join(
                        SeedDomain,
                        SeedDomain.id == Briefing.domain_id,
                    )
                    .where(Briefing.id == briefing_id)
                )
            ).first()
            if row is None:
                raise NotFoundError(
                    "简报不存在。", code=BRIEFING_NOT_FOUND
                )
            briefing, domain_name = row
            return await self._detail_payload(
                session,
                briefing,
                domain_name,
                after_seq=after_seq,
                limit=limit,
            )

    async def list_entries(
        self,
        briefing_id: str,
        *,
        after_seq: int = 0,
        limit: int = 50,
        kind: str | None = None,
    ) -> dict:
        if after_seq < 0:
            raise ValidationError(
                "简报游标无效。", code=BRIEFING_CURSOR_INVALID
            )
        if kind and kind not in TECH_KINDS:
            raise ValidationError("简报条目类型无效。")
        async with self._session_factory() as session:
            briefing = await session.get(Briefing, briefing_id)
            if briefing is None:
                raise NotFoundError(
                    "简报不存在。", code=BRIEFING_NOT_FOUND
                )
            entries, next_seq, has_more = await self._load_entries(
                session,
                briefing_id,
                after_seq=after_seq,
                limit=limit,
                kind=kind,
                kinds=TECH_KINDS,
            )
            total = int(
                await session.scalar(
                    select(func.count(BriefingEntry.id)).where(
                        BriefingEntry.briefing_id == briefing_id,
                        BriefingEntry.kind.in_(TECH_KINDS),
                    )
                )
                or 0
            )
            counts_rows = (
                await session.execute(
                    select(
                        BriefingEntry.kind,
                        func.count(BriefingEntry.id),
                    )
                    .where(
                        BriefingEntry.briefing_id == briefing_id,
                        BriefingEntry.status == "ACTIVE",
                        BriefingEntry.kind.in_(TECH_KINDS),
                    )
                    .group_by(BriefingEntry.kind)
                )
            ).all()
            counts = {
                str(kind_value): int(count)
                for kind_value, count in counts_rows
            }
        entry_meta = await _entry_color_meta(
            session, briefing, entries
        )
        payload = _entries_payload(
            entries,
            next_seq=next_seq,
            has_more=has_more,
            entry_meta=entry_meta,
        )
        payload["briefing"] = {
            "status": briefing.status,
            "updated_at": _iso(briefing.updated_at),
            "digest_updated_at": _iso(briefing.digest_updated_at),
            "period_end": briefing.period_end.isoformat(),
            "entry_count": total,
            "counts": counts,
        }
        return payload

    async def list_content_changes(
        self,
        *,
        domain_id: str | None = None,
        kinds: tuple[str, ...] = SYSTEM_CHANGE_KINDS,
        days: int = 30,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Read the system-change projection formerly shown in briefings.

        This is a read-only projection over ``briefing_entries``. Deleting a
        briefing still cascades to its entries; the v1 contract accepts that
        trade-off instead of introducing a second ledger.
        """
        if domain_id:
            await self._get_domain(domain_id)
        allowed = set(SYSTEM_CHANGE_KINDS)
        if not kinds or any(kind not in allowed for kind in kinds):
            raise ValidationError("内容变更类型无效。")
        bounded_days = max(1, min(int(days), 365))
        since = utcnow() - timedelta(days=bounded_days)
        occurred = func.coalesce(
            BriefingEntry.occurred_at, BriefingEntry.created_at
        )
        conditions = [
            BriefingEntry.kind.in_(kinds),
            occurred >= since,
        ]
        if domain_id:
            conditions.append(Briefing.domain_id == domain_id)
        if status:
            conditions.append(BriefingEntry.status == status)
        async with self._session_factory() as session:
            total = int(
                await session.scalar(
                    select(func.count(BriefingEntry.id))
                    .join(
                        Briefing,
                        Briefing.id == BriefingEntry.briefing_id,
                    )
                    .where(*conditions)
                )
                or 0
            )
            rows = (
                await session.execute(
                    select(BriefingEntry, Briefing, SeedDomain.name)
                    .join(
                        Briefing,
                        Briefing.id == BriefingEntry.briefing_id,
                    )
                    .join(
                        SeedDomain,
                        SeedDomain.id == Briefing.domain_id,
                    )
                    .where(*conditions)
                    .order_by(
                        occurred.desc(),
                        BriefingEntry.created_at.desc(),
                        BriefingEntry.id.desc(),
                    )
                    .offset(max(0, int(offset)))
                    .limit(max(1, min(int(limit), 500)))
                )
            ).all()
        citation_cache: dict[str, dict] = {}
        changes: list[dict] = []
        for entry, briefing, domain_name in rows:
            index = citation_cache.get(briefing.id)
            if index is None:
                index = _citation_index(
                    briefing, _json_loads(briefing.content_json)
                )
                citation_cache[briefing.id] = index
            item = _entry_payload(entry)
            item.update(
                {
                    "change_id": entry.id,
                    "briefing_id": briefing.id,
                    "briefing_date": briefing.briefing_date.isoformat(),
                    "domain_id": briefing.domain_id,
                    "domain_name": domain_name,
                    "citation_entry": (
                        index.get(entry.citation)
                        if entry.citation
                        else None
                    ),
                }
            )
            changes.append(item)
        shown = max(0, int(offset)) + len(changes)
        has_more = shown < total
        return {
            "changes": changes,
            "total": total,
            "has_more": has_more,
            "next_offset": shown if has_more else None,
            "days": bounded_days,
            "kinds": list(kinds),
        }

    async def delete_briefing(self, briefing_id: str) -> dict:
        async with self._session_factory() as session:
            briefing = await session.get(Briefing, briefing_id)
            if briefing is None:
                raise NotFoundError(
                    "简报不存在。", code=BRIEFING_NOT_FOUND
                )
            payload = {
                "briefing_id": briefing.id,
                "domain_id": briefing.domain_id,
                "briefing_date": briefing.briefing_date.isoformat(),
                "deleted": True,
            }
            await session.delete(briefing)
            await session.commit()
        return payload

    async def _detail_payload(
        self,
        session: AsyncSession,
        briefing: Briefing,
        domain_name: str | None,
        *,
        after_seq: int = 0,
        limit: int = 50,
    ) -> dict:
        entries, next_seq, has_more = await self._load_entries(
            session,
            briefing.id,
            after_seq=after_seq,
            limit=limit,
            kind=None,
            kinds=TECH_KINDS,
        )
        all_entries = list(
            (
                await session.execute(
                    select(BriefingEntry)
                    .where(BriefingEntry.briefing_id == briefing.id)
                    .order_by(BriefingEntry.seq)
                )
            )
            .scalars()
            .all()
        )
        entry_count = len(all_entries)
        tech_entry_count = sum(
            1 for entry in all_entries if entry.kind in TECH_KINDS
        )
        system_entry_count = sum(
            1
            for entry in all_entries
            if entry.kind in SYSTEM_CHANGE_KINDS
        )
        entry_kinds = {
            entry.id: entry.kind for entry in all_entries
        }
        entry_meta = await _entry_color_meta(
            session, briefing, entries
        )
        content = _json_loads(briefing.content_json)
        citation_index = _citation_index(briefing, content)
        include_patch_news = await read_source_bool(
            session,
            "news_scan_include_patch",
            default=False,
        )
        sections = {
            key: (
                _section_from_entries(
                    key,
                    all_entries,
                    citation_index,
                    include_patch_news=include_patch_news,
                )
                if all_entries
                else _legacy_section(content, key)
            )
            for key in (
                "news_scan",
                "core_progress",
                "cross_domain",
            )
        }
        payload = _summary_payload(
            briefing,
            domain_name,
            entry_count,
            tech_entry_count=tech_entry_count,
            system_entry_count=system_entry_count,
            entry_kinds=entry_kinds,
        )
        payload.update(
            {
                **sections,
                "optional_commentary": _optional_commentary(
                    briefing, content
                ),
                "entries": [
                    _entry_payload(
                        entry, **entry_meta.get(entry.id, {})
                    )
                    for entry in entries
                ],
                "next_seq": next_seq,
                "has_more": has_more,
                "citation_index": citation_index,
                "meta": _briefing_meta(briefing, content),
                "generated_by_model": briefing.generated_by_model,
                "opened_by": briefing.opened_by,
                "trigger_source": briefing.trigger_source,
            }
        )
        return payload

    async def _load_entries(
        self,
        session: AsyncSession,
        briefing_id: str,
        *,
        after_seq: int,
        limit: int,
        kind: str | None,
        kinds: tuple[str, ...] | None = None,
    ) -> tuple[list[BriefingEntry], int, bool]:
        bounded_limit = max(1, min(int(limit), 200))
        condition = [
            BriefingEntry.briefing_id == briefing_id,
        ]
        if kind:
            condition.append(BriefingEntry.kind == kind)
        elif kinds:
            condition.append(BriefingEntry.kind.in_(kinds))
        max_seq = int(
            await session.scalar(
                select(func.max(BriefingEntry.seq)).where(
                    *condition
                )
            )
            or 0
        )
        if after_seq > 0:
            condition.append(BriefingEntry.seq > after_seq)
            query = (
                select(BriefingEntry)
                .where(*condition)
                .order_by(BriefingEntry.seq)
                .limit(bounded_limit)
            )
        else:
            query = (
                select(BriefingEntry)
                .where(*condition)
                .order_by(BriefingEntry.seq.desc())
                .limit(bounded_limit)
            )
        entries = list(
            (await session.execute(query)).scalars().all()
        )
        if after_seq > 0:
            next_seq = (
                max(entry.seq for entry in entries)
                if entries
                else max(after_seq, max_seq)
            )
        else:
            next_seq = max_seq
        total = int(
            await session.scalar(
                select(func.count(BriefingEntry.id)).where(
                    *condition
                )
            )
            or 0
        )
        has_more = total > len(entries)
        return entries, next_seq, has_more
