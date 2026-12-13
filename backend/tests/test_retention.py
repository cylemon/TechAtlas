from __future__ import annotations

from datetime import datetime, timedelta

import respx
from httpx import Response
from sqlalchemy import select

from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    DataSource,
    DomainSource,
    Entity,
    EvidenceLink,
    SeedDomain,
    Source,
    SourceDomainProcessing,
    SourceDomainRoute,
    SourceMention,
)

FEED_URL = "https://example.com/retention-feed.xml"


def _rss_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel><title>Feed</title>'
        "<item><title>Retention paper</title>"
        "<link>https://example.com/retention-paper</link>"
        "<guid>retention-paper-1</guid>"
        "<description>Agent memory summary for retention.</description>"
        "<pubDate>Tue, 02 Dec 2025 09:00:00 GMT</pubDate>"
        "</item></channel></rss>"
    )


async def _seed_favorite_graph(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id="dom_keep", name="Retention Domain")
        )
        session.add(
            Source(
                id="src_keep",
                source_kind="ARXIV",
                external_id="2602.00001",
                title="Keep this source",
                url="https://arxiv.org/abs/2602.00001",
                raw_content_hash="hash-keep",
                raw_excerpt="Evidence excerpt must remain.",
            )
        )
        await session.flush()
        session.add(
            Entity(
                id="ent_keep",
                domain_id="dom_keep",
                name="Agent Memory",
                normalized_name="agentmemory",
                entity_type="CONCEPT",
                confidence_score=0.9,
                status="VERIFIED",
            )
        )
        await session.flush()
        session.add(
            EvidenceLink(
                id="link_keep",
                target_type="ENTITY",
                target_id="ent_keep",
                source_id="src_keep",
                evidence_quote="Evidence excerpt must remain.",
            )
        )
        await session.commit()


async def test_favorite_endpoint_updates_graph_detail(
    client, app
) -> None:
    await _seed_favorite_graph(app)

    response = await client.patch(
        "/api/v1/sources/src_keep/favorite",
        json={"saved": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "source_id": "src_keep",
        "saved_by_user": True,
        "retention_state": "ACTIVE",
    }

    detail = await client.get("/api/v1/entities/ent_keep/detail")
    source = detail.json()["data"]["evidence_links"][0]["source"]
    assert source["saved_by_user"] is True
    assert source["retention_state"] == "ACTIVE"

    async with app.state.session_factory() as session:
        row = await session.get(Source, "src_keep")
        assert row is not None
        row.retention_state = "EXCERPT_PURGED"
        row.excerpt_purged_at = utcnow()
        await session.commit()

    detail = await client.get("/api/v1/entities/ent_keep/detail")
    source = detail.json()["data"]["evidence_links"][0]["source"]
    assert source["saved_by_user"] is True
    assert source["retention_state"] == "EXCERPT_PURGED"

    response = await client.patch(
        "/api/v1/sources/src_keep/favorite",
        json={"saved": False},
    )
    assert response.status_code == 200
    assert response.json()["data"]["saved_by_user"] is False
    assert response.json()["data"]["retention_state"] == (
        "EXCERPT_PURGED"
    )

    response = await client.patch(
        "/api/v1/sources/src_missing/favorite",
        json={"saved": True},
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40407


async def test_source_delete_blocks_evidence_and_cleans_references(
    client, app
) -> None:
    await _seed_favorite_graph(app)

    blocked = await client.delete("/api/v1/sources/src_keep")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == 40906

    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id="dom_free", name="Free Domain")
        )
        await session.flush()
        session.add(
            Source(
                id="src_free",
                source_kind="RSS_ATOM",
                title="Free source",
                raw_content_hash="hash-free",
                raw_excerpt="free excerpt",
            )
        )
        await session.flush()
        session.add(
            CandidateDomainPool(
                id="cand_free",
                candidate_name="Free Candidate",
                normalized_key="freecandidate",
                supporting_source_ids_json='["src_free", "src_other"]',
                supporting_source_count=2,
            )
        )
        session.add(
            SourceDomainProcessing(
                evidence_source_id="src_free",
                domain_id="dom_free",
                status="PENDING",
            )
        )
        await session.commit()

    deleted = await client.delete("/api/v1/sources/src_free")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {
        "source_id": "src_free",
        "deleted": True,
        "deleted_processing_count": 1,
        "candidate_reference_count": 1,
    }

    async with app.state.session_factory() as session:
        assert await session.get(Source, "src_free") is None
        processing = await session.scalar(
            select(SourceDomainProcessing).where(
                SourceDomainProcessing.evidence_source_id == "src_free"
            )
        )
        assert processing is None
        candidate = await session.get(CandidateDomainPool, "cand_free")
        assert candidate is not None
        assert candidate.supporting_source_ids_json == '["src_other"]'
        assert candidate.supporting_source_count == 1

    missing = await client.delete("/api/v1/sources/src_missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == 40407


async def _seed_retention_sources(
    app, now: datetime
) -> None:
    old = now - timedelta(days=31)
    fresh = now - timedelta(days=29)
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id="dom_retention", name="Retention Domain")
        )
        sources = [
            Source(
                id="src_eligible",
                source_kind="RSS_ATOM",
                title="Eligible",
                raw_content_hash="hash-eligible",
                raw_excerpt="eligible excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_fresh",
                source_kind="RSS_ATOM",
                title="Fresh",
                raw_content_hash="hash-fresh",
                raw_excerpt="fresh excerpt",
                fetched_at=fresh,
            ),
            Source(
                id="src_evidence",
                source_kind="RSS_ATOM",
                title="Evidence",
                raw_content_hash="hash-evidence",
                raw_excerpt="evidence excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_candidate",
                source_kind="RSS_ATOM",
                title="Candidate",
                raw_content_hash="hash-candidate",
                raw_excerpt="candidate excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_saved",
                source_kind="RSS_ATOM",
                title="Saved",
                raw_content_hash="hash-saved",
                raw_excerpt="saved excerpt",
                fetched_at=old,
                saved_by_user=True,
            ),
            Source(
                id="src_pending",
                source_kind="RSS_ATOM",
                title="Pending",
                raw_content_hash="hash-pending",
                raw_excerpt="pending excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_failed",
                source_kind="RSS_ATOM",
                title="Failed",
                raw_content_hash="hash-failed",
                raw_excerpt="failed excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_failed_exhausted",
                source_kind="RSS_ATOM",
                title="Failed exhausted",
                raw_content_hash="hash-failed-exhausted",
                raw_excerpt="failed exhausted excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_done",
                source_kind="RSS_ATOM",
                title="Done",
                raw_content_hash="hash-done",
                raw_excerpt="done excerpt",
                fetched_at=old,
            ),
            Source(
                id="src_already_purged",
                source_kind="RSS_ATOM",
                title="Already purged",
                raw_content_hash="hash-already",
                raw_excerpt=None,
                retention_state="EXCERPT_PURGED",
                excerpt_purged_at=old,
                fetched_at=old,
            ),
        ]
        session.add_all(sources)
        await session.flush()
        session.add(
            EvidenceLink(
                id="link_retention",
                target_type="ENTITY",
                target_id="ent_missing",
                source_id="src_evidence",
                evidence_quote="evidence excerpt",
            )
        )
        session.add(
            CandidateDomainPool(
                id="cand_retention",
                candidate_name="Agent Memory",
                normalized_key="agent-memory",
                supporting_source_ids_json='["src_candidate"]',
            )
        )
        session.add_all(
            [
                SourceDomainProcessing(
                    evidence_source_id="src_pending",
                    domain_id="dom_retention",
                    status="PENDING",
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_failed",
                    domain_id="dom_retention",
                    status="FAILED",
                    attempts=0,
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_failed_exhausted",
                    domain_id="dom_retention",
                    status="FAILED",
                    attempts=3,
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_done",
                    domain_id="dom_retention",
                    status="DONE",
                ),
            ]
        )
        await session.commit()


async def test_cleanup_purges_only_low_value_expired_excerpts(
    client, app
) -> None:
    now = datetime(2026, 12, 5, 12, 0, 0)
    await _seed_retention_sources(app, now)

    result = await app.state.retention_service.purge_expired(
        now=now
    )
    assert result["purged"] == 3
    assert result["retention_days"] == 30
    assert result["candidate_source_count"] == 1

    async with app.state.session_factory() as session:
        rows = {
            row.id: row
            for row in (
                (await session.execute(select(Source))).scalars()
            )
        }
        for source_id in (
            "src_eligible",
            "src_done",
            "src_failed_exhausted",
        ):
            assert rows[source_id].raw_excerpt is None
            assert rows[source_id].retention_state == (
                "EXCERPT_PURGED"
            )
            assert rows[source_id].excerpt_purged_at == now
        for source_id in (
            "src_fresh",
            "src_evidence",
            "src_candidate",
            "src_saved",
            "src_pending",
            "src_failed",
        ):
            assert rows[source_id].raw_excerpt is not None
            assert rows[source_id].retention_state == "ACTIVE"
            assert rows[source_id].excerpt_purged_at is None
        assert rows["src_already_purged"].excerpt_purged_at == (
            now - timedelta(days=31)
        )

    second = await app.state.retention_service.purge_expired(
        now=now + timedelta(hours=1)
    )
    assert second["purged"] == 0


async def test_unfavorite_returns_source_to_cleanup_window(
    client, app
) -> None:
    now = datetime(2026, 12, 5, 12, 0, 0)
    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_toggle",
                source_kind="WEB_PAGE",
                title="Toggle",
                raw_content_hash="hash-toggle",
                raw_excerpt="toggle excerpt",
                fetched_at=now - timedelta(days=31),
                saved_by_user=True,
            )
        )
        await session.commit()

    kept = await app.state.retention_service.purge_expired(now=now)
    assert kept["purged"] == 0

    response = await client.patch(
        "/api/v1/sources/src_toggle/favorite",
        json={"saved": False},
    )
    assert response.status_code == 200

    purged = await app.state.retention_service.purge_expired(
        now=now
    )
    assert purged["purged"] == 1
    async with app.state.session_factory() as session:
        source = await session.get(Source, "src_toggle")
        assert source is not None
        assert source.raw_excerpt is None
        assert source.retention_state == "EXCERPT_PURGED"
        assert source.saved_by_user is False


async def test_refetch_restores_purged_excerpt(
    client, app
) -> None:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Retention feed",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": FEED_URL,
        },
    )
    assert response.status_code == 200, response.text
    channel = response.json()["data"]

    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id="dom_feed", name="Feed Domain")
        )
        await session.flush()
        session.add(
            DomainSource(
                domain_id="dom_feed",
                data_source_id=channel["id"],
            )
        )
        await session.commit()

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml())
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        source = await session.scalar(select(Source))
        assert source is not None
        assert source.raw_excerpt
        source.raw_excerpt = None
        source.retention_state = "EXCERPT_PURGED"
        source.excerpt_purged_at = utcnow()
        channel_row = await session.get(
            DataSource, channel["id"]
        )
        assert channel_row is not None
        channel_row.last_attempt_at = utcnow() - timedelta(
            seconds=channel_row.fetch_interval_sec + 1
        )
        await session.commit()
        source_id = source.id

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml())
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        source = await session.get(Source, source_id)
        assert source is not None
        assert source.raw_excerpt
        assert source.retention_state == "ACTIVE"
        assert source.excerpt_purged_at is None


async def test_purge_expired_removes_old_routes_and_mentions(
    client, app
) -> None:
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id="dom_pool_retention", name="Pool Retention")
        )
        session.add(
            DataSource(
                id="ds_pool_retention",
                name="Pool Feed",
                adapter_type="RSS_ATOM",
                endpoint_or_query="https://example.com/pool-retention.xml",
                adapter_config_json="{}",
                status="ACTIVE",
            )
        )
        await session.flush()
        session.add(
            Source(
                id="src_pool_retention",
                channel_id="ds_pool_retention",
                source_kind="RSS_ATOM",
                title="Agent retention",
                url="https://example.com/retention-item",
                raw_content_hash="hash-pool-retention",
                fetched_at=now - timedelta(days=200),
            )
        )
        await session.flush()
        session.add(
            SourceDomainRoute(
                id="route_old",
                evidence_source_id="src_pool_retention",
                domain_id="dom_pool_retention",
                data_source_id="ds_pool_retention",
                route_origin="POOL",
                score=0.8,
                reason_json="{}",
                selected=False,
                created_at=now - timedelta(days=120),
            )
        )
        session.add(
            SourceMention(
                source_id="src_pool_retention",
                data_source_id="ds_pool_retention",
                first_seen_at=now - timedelta(days=200),
                last_seen_at=now - timedelta(days=200),
            )
        )
        await session.commit()

    result = await app.state.retention_service.purge_expired(
        now=now
    )

    assert result["purged_source_routes"] == 1
    assert result["purged_source_mentions"] == 1
    async with app.state.session_factory() as session:
        assert (
            await session.get(SourceDomainRoute, "route_old")
            is None
        )
        assert (
            await session.get(
                SourceMention,
                ("src_pool_retention", "ds_pool_retention"),
            )
            is None
        )
