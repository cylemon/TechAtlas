"""Deterministic multi-source resonance for briefing NEWS entries.

Entries are never merged or deleted. The service only annotates each entry
with how many independent data sources carried the same event.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    BriefingEntry,
    DataSource,
    Source,
    SourceMention,
)

_TRACKING_PREFIXES = ("utm_", "ref_", "mc_")
_TOKEN_RE = re.compile(r"[a-z0-9]+|[一-鿿]", re.IGNORECASE)
TITLE_WINDOW_HOURS = 72
TITLE_JACCARD = 0.6


def canonical_url(value: str | None) -> str | None:
    raw = (value or "").strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    if not parts.scheme or not parts.netloc:
        return None
    query = [
        (key, item)
        for key, item in parse_qsl(parts.query, keep_blank_values=True)
        if not key.casefold().startswith(_TRACKING_PREFIXES)
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (
            parts.scheme.casefold(),
            parts.netloc.casefold(),
            path,
            urlencode(sorted(query)),
            "",
        )
    )


def normalize_title(value: str | None) -> str:
    return " ".join((value or "").split()).casefold()


def title_tokens(value: str | None) -> set[str]:
    return {
        token.casefold()
        for token in _TOKEN_RE.findall(normalize_title(value))
        if len(token) >= 2
    }


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def event_key_for(source: Source) -> str:
    if source.external_id:
        return f"ext:{source.source_kind}:{source.external_id}"
    url = canonical_url(source.url)
    if url:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return f"url:{digest}"
    title = normalize_title(source.title)
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()
    return f"title:{digest}"


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, value: int) -> int:
        while self._parent[value] != value:
            self._parent[value] = self._parent[
                self._parent[value]
            ]
            value = self._parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self._parent[right_root] = left_root


def _entry_source_ids(entry: BriefingEntry) -> set[str]:
    payload = {}
    try:
        import json

        parsed = json.loads(entry.payload_json or "{}")
        if isinstance(parsed, dict):
            payload = parsed
    except (TypeError, ValueError):
        payload = {}
    values: set[str] = set()
    source_id = payload.get("source_id")
    if source_id:
        values.add(str(source_id))
    if entry.citation and entry.citation.startswith("source:"):
        values.add(entry.citation.split(":", 1)[1])
    return values


async def recompute_edition(
    session: AsyncSession, briefing_id: str
) -> int:
    entries = (
        (
            await session.execute(
                select(BriefingEntry).where(
                    BriefingEntry.briefing_id == briefing_id,
                    BriefingEntry.kind == "NEWS",
                    BriefingEntry.status == "ACTIVE",
                )
            )
        )
        .scalars()
        .all()
    )
    keyed = [entry for entry in entries if entry.event_key]
    if not keyed:
        return 0
    union = _UnionFind(len(keyed))
    by_key: dict[str, int] = {}
    for index, entry in enumerate(keyed):
        previous = by_key.get(entry.event_key or "")
        if previous is not None:
            union.union(previous, index)
        else:
            by_key[entry.event_key or ""] = index
    for left in range(len(keyed)):
        if not str(keyed[left].event_key).startswith("title:"):
            continue
        for right in range(left + 1, len(keyed)):
            if not str(keyed[right].event_key).startswith(
                "title:"
            ):
                continue
            left_time = keyed[left].occurred_at
            right_time = keyed[right].occurred_at
            if (
                left_time is not None
                and right_time is not None
                and abs(left_time - right_time)
                > timedelta(hours=TITLE_WINDOW_HOURS)
            ):
                continue
            similarity = jaccard(
                title_tokens(keyed[left].title or keyed[left].text),
                title_tokens(
                    keyed[right].title or keyed[right].text
                ),
            )
            if similarity >= TITLE_JACCARD:
                union.union(left, right)

    groups: dict[int, list[BriefingEntry]] = {}
    for index, entry in enumerate(keyed):
        groups.setdefault(union.find(index), []).append(entry)

    total = 0
    for group in groups.values():
        source_ids: set[str] = set()
        data_source_ids: set[str] = set()
        for entry in group:
            source_ids.update(_entry_source_ids(entry))
            try:
                import json

                payload = json.loads(entry.payload_json or "{}")
            except (TypeError, ValueError):
                payload = {}
            if isinstance(payload, dict) and payload.get(
                "data_source_id"
            ):
                data_source_ids.add(
                    str(payload["data_source_id"])
                )
        if source_ids:
            data_source_ids.update(
                (
                    await session.execute(
                        select(SourceMention.data_source_id)
                        .where(
                            SourceMention.source_id.in_(
                                sorted(source_ids)
                            )
                        )
                    )
                )
                .scalars()
                .all()
            )
            channels = (
                await session.execute(
                    select(Source.channel_id).where(
                        Source.id.in_(sorted(source_ids)),
                        Source.channel_id.is_not(None),
                    )
                )
            ).scalars().all()
            data_source_ids.update(
                str(item) for item in channels if item
            )
        count = len({item for item in data_source_ids if item})
        categories = set()
        if data_source_ids:
            categories = {
                str(item).upper()
                for item in (
                    await session.execute(
                        select(DataSource.source_category).where(
                            DataSource.id.in_(
                                sorted(data_source_ids)
                            )
                        )
                    )
                )
                .scalars()
                .all()
                if item
            }
        if count >= 3:
            level = "CORE"
        elif count >= 2:
            level = "WATCH"
        else:
            level = "NORMAL"
        if (
            count >= 2
            and {"OFFICIAL", "COMMUNITY"} <= categories
        ):
            level = "CORE"
        for entry in group:
            entry.resonance_count = count
            entry.resonance_level = level
        total += len(group)
    await session.flush()
    return total
