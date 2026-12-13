from __future__ import annotations

import json

from sqlalchemy import select

from app.db.base import utcnow
from app.db.models import (
    BriefingEntry,
    DataSource,
    SeedDomain,
    Source,
    SourceMention,
)
from app.services.resonance import (
    canonical_url,
    jaccard,
    title_tokens,
)

DOMAIN_ID = "dom_resonance"
SOURCE_ID = "src_resonance"


async def _seed_domain(app, *, domain_id: str = DOMAIN_ID) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=domain_id,
                name="AI Agent",
                keywords_json=json.dumps(["agent"]),
                is_active=True,
            )
        )
        await session.commit()


async def _seed_mention(
    app,
    *,
    index: int,
    title: str,
    url: str | None = "https://example.com/agent-release",
    category: str = "MEDIA",
    create_source: bool = False,
) -> str:
    data_source_id = f"ds_res_{index}"
    async with app.state.session_factory() as session:
        session.add(
            DataSource(
                id=data_source_id,
                name=f"Resonance Feed {index}",
                adapter_type="RSS_ATOM",
                endpoint_or_query=f"https://example.com/feed-{index}.xml",
                adapter_config_json="{}",
                source_category=category,
                status="ACTIVE",
            )
        )
        await session.flush()
        if create_source:
            session.add(
                Source(
                    id=SOURCE_ID,
                    channel_id=data_source_id,
                    source_kind="RSS_ATOM",
                    title=title,
                    url=url,
                    raw_content_hash=f"hash-{SOURCE_ID}",
                    raw_excerpt="Agent tool use update.",
                    fetched_at=utcnow(),
                )
            )
            await session.flush()
        session.add(
            SourceMention(
                source_id=SOURCE_ID,
                data_source_id=data_source_id,
                first_seen_at=utcnow(),
                last_seen_at=utcnow(),
            )
        )
        await session.commit()
    return data_source_id


async def _append(
    app,
    data_source_id: str,
    domain_id: str = DOMAIN_ID,
) -> BriefingEntry:
    service = app.state.briefing_entry_service
    async with app.state.session_factory() as session:
        domain = await session.get(SeedDomain, domain_id)
        source = await session.get(Source, SOURCE_ID)
        data_source = await session.get(DataSource, data_source_id)
        assert domain is not None
        assert source is not None
        assert data_source is not None
        entry = await service.append_news(
            session,
            domain=domain,
            source=source,
            data_source=data_source,
            occurred_at=source.fetched_at,
        )
        await session.commit()
        assert entry is not None
        return entry


async def _entries(app) -> list[BriefingEntry]:
    async with app.state.session_factory() as session:
        return (
            (
                await session.execute(
                    select(BriefingEntry).where(
                        BriefingEntry.kind == "NEWS"
                    )
                )
            )
            .scalars()
            .all()
        )


async def test_two_mentions_make_watch(client, app) -> None:
    await _seed_domain(app)
    first = await _seed_mention(
        app, index=1, title="Agent release", create_source=True
    )
    await _seed_mention(app, index=2, title="Agent release copy")
    entry = await _append(app, first)

    assert entry.resonance_count == 2
    assert entry.resonance_level == "WATCH"


async def test_three_mentions_upgrade_to_core(client, app) -> None:
    await _seed_domain(app)
    first = await _seed_mention(
        app, index=1, title="Agent release", create_source=True
    )
    for index in (2, 3):
        await _seed_mention(
            app, index=index, title=f"Agent release {index}"
        )
    entry = await _append(app, first)

    assert entry.resonance_count == 3
    assert entry.resonance_level == "CORE"


async def test_official_and_community_upgrade_watch_to_core(
    client, app
) -> None:
    await _seed_domain(app)
    first = await _seed_mention(
        app,
        index=1,
        title="Agent release official",
        category="OFFICIAL",
        create_source=True,
    )
    await _seed_mention(
        app,
        index=2,
        title="Agent release community",
        category="COMMUNITY",
    )
    entry = await _append(app, first)

    assert entry.resonance_count == 2
    assert entry.resonance_level == "CORE"


async def test_resonance_can_be_disabled(client, app) -> None:
    app.state.settings.source_resonance_enabled = False
    await _seed_domain(app)
    first = await _seed_mention(
        app, index=1, title="Agent release", create_source=True
    )
    await _seed_mention(app, index=2, title="Agent release copy")
    entry = await _append(app, first)

    assert entry.resonance_count == 0
    assert entry.resonance_level == "NORMAL"


def test_title_similarity_and_url_canonicalization() -> None:
    left = title_tokens("Agent tool-use benchmark")
    right = title_tokens("Agent tool use benchmark")
    assert jaccard(left, right) >= 0.6
    assert canonical_url(
        "HTTPS://Example.com/Post/?utm_source=x&b=2&a=1#top"
    ) == "https://example.com/Post?a=1&b=2"
