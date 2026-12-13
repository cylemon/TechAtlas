from __future__ import annotations

from datetime import timedelta
from xml.sax.saxutils import escape

import respx
from httpx import Response
from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (
    DataSource,
    DomainSource,
    IngestionJob,
    SeedDomain,
    Source,
    SourceDomainProcessing,
    SourceMention,
)

FEED_URL = "https://example.com/feed.xml"
ARXIV_URL = "https://export.arxiv.org/api/query"


def _rss_xml(items: list[dict]) -> str:
    entries = []
    for item in items:
        title = escape(item.get("title", "Untitled"))
        link = escape(item.get("link", "https://example.com/article"))
        description = escape(item.get("description", "Summary"))
        guid = escape(item.get("guid", link))
        entries.append(
            "<item>"
            f"<title>{title}</title>"
            f"<link>{link}</link>"
            f'<guid isPermaLink="true">{guid}</guid>'
            f"<description>{description}</description>"
            "<pubDate>Tue, 02 Dec 2025 09:00:00 GMT</pubDate>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel><title>Feed</title>'
        + "".join(entries)
        + "</channel></rss>"
    )


def _feed_items(count: int = 2) -> list[dict]:
    return [
        {
            "title": f"Agent paper {index}",
            "link": f"https://example.com/articles/{index}",
            "description": f"Robot learning summary {index}",
            "guid": f"guid-{index}",
        }
        for index in range(count)
    ]


async def _create_rss_source(
    client,
    *,
    name: str = "Example RSS",
    endpoint: str = FEED_URL,
    config: dict | None = None,
    interval: int = 21600,
) -> dict:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": name,
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": endpoint,
            "adapter_config": config or {},
            "fetch_interval_sec": interval,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _subscribe(
    app,
    source_id: str,
    *,
    domain_id: str = "dom_ai",
    name: str = "AI Agent",
    is_active: bool = True,
) -> None:
    async with app.state.session_factory() as session:
        if await session.get(SeedDomain, domain_id) is None:
            session.add(
                SeedDomain(
                    id=domain_id,
                    name=name,
                    is_active=is_active,
                )
            )
            await session.flush()
        session.add(
            DomainSource(
                domain_id=domain_id,
                data_source_id=source_id,
                # These tests exercise steady-state ingestion; the
                # first-fetch baseline behavior has its own test.
                baseline_completed_at=utcnow(),
            )
        )
        await session.commit()


async def _job_count(app) -> int:
    async with app.state.session_factory() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(IngestionJob)
            )
            or 0
        )


async def _make_source_due(app, source_id: str) -> None:
    async with app.state.session_factory() as session:
        row = await session.get(DataSource, source_id)
        assert row is not None
        row.last_attempt_at = utcnow() - timedelta(
            seconds=row.fetch_interval_sec
        )
        await session.commit()


async def test_create_and_list_source(client) -> None:
    response = await client.get("/api/v1/data-sources")
    assert response.status_code == 200
    assert response.json()["data"]["items"] == []

    source = await _create_rss_source(
        client,
        config={
            "include_keywords": [" agent ", "agent", ""],
            "exclude_keywords": ["招聘"],
        },
    )
    assert source["adapter_type"] == "RSS_ATOM"
    assert source["status"] == "ACTIVE"
    assert source["fetch_interval_sec"] == 21600
    assert source["adapter_config"] == {
        "include_keywords": ["agent"],
        "exclude_keywords": ["招聘"],
    }
    assert source["scheduled"] is False
    assert source["schedule_reason"] == "NO_ACTIVE_DOMAIN"
    assert source["bound_domains"] == []
    assert source["active_job"] is None

    response = await client.get("/api/v1/data-sources")
    items = response.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["id"] == source["id"]


async def test_create_source_validation(client) -> None:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Bad GitHub repo",
            "adapter_type": "GITHUB_TOPIC",
            "endpoint_or_query": "https://github.com/octocat/Hello-World",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == 42202

    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Bad RSS",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": "not-a-url",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == 42202

    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Bad interval",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": FEED_URL,
            "fetch_interval_sec": 30,
        },
    )
    assert response.status_code == 422

    await _create_rss_source(client)
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Duplicate",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": FEED_URL,
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == 40902


async def test_create_all_supported_adapter_types(client) -> None:
    cases = [
        {
            "name": "arXiv AI",
            "adapter_type": "ARXIV",
            "endpoint_or_query": "cat:cs.AI",
            "adapter_config": {},
        },
        {
            "name": "Semantic Scholar agents",
            "adapter_type": "SEMANTIC_SCHOLAR",
            "endpoint_or_query": "agent systems",
            "adapter_config": {},
        },
        {
            "name": "Example RSS",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": "https://example.com/all.xml",
            "adapter_config": {},
        },
        {
            "name": "GitHub Hello World",
            "adapter_type": "GITHUB_TOPIC",
            "endpoint_or_query": "octocat/Hello-World",
            "adapter_config": {},
        },
        {
            "name": "News monitor",
            "adapter_type": "WEB_MONITOR",
            "endpoint_or_query": "https://example.com/news",
            "adapter_config": {
                "item_selector": "article",
                "title_selector": "h2",
            },
        },
    ]
    created: dict[str, dict] = {}
    for payload in cases:
        response = await client.post(
            "/api/v1/data-sources", json=payload
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        created[data["adapter_type"]] = data

    assert created["SEMANTIC_SCHOLAR"]["adapter_config"] == {
        "fields": [
            "title",
            "abstract",
            "url",
            "publicationDate",
            "externalIds",
        ],
        "max_results": 50,
    }
    assert created["GITHUB_TOPIC"]["adapter_config"] == {
        "kind": "repo",
        "events": ["release"],
    }
    assert created["WEB_MONITOR"]["adapter_config"] == {
        "format": "css",
        "item_selector": "article",
        "title_selector": "h2",
        "link_selector": None,
        "content_selector": None,
        "include_keywords": [],
        "exclude_keywords": [],
    }

    response = await client.get("/api/v1/data-sources")
    items = response.json()["data"]["items"]
    assert {item["adapter_type"] for item in items} == {
        "ARXIV",
        "SEMANTIC_SCHOLAR",
        "RSS_ATOM",
        "GITHUB_TOPIC",
        "WEB_MONITOR",
    }


async def test_update_source_and_adapter_lock(client) -> None:
    source = await _create_rss_source(client)

    response = await client.patch(
        f"/api/v1/data-sources/{source['id']}",
        json={"name": "Renamed feed", "status": "PAUSED"},
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["name"] == "Renamed feed"
    assert updated["status"] == "PAUSED"
    assert updated["schedule_reason"] == "PAUSED"
    assert updated["scheduled"] is False

    response = await client.patch(
        f"/api/v1/data-sources/{source['id']}",
        json={"adapter_type": "ARXIV"},
    )
    assert response.status_code == 422

    response = await client.patch(
        f"/api/v1/data-sources/{source['id']}",
        json={
            "name": "Renamed again",
            "status": "ACTIVE",
            "endpoint_or_query": "https://example.com/other.xml",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["endpoint_or_query"] == (
        "https://example.com/other.xml"
    )


async def test_scheduled_ingestion_upserts_sources_and_dispatches(
    client, app
) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["scheduled"] is True
    assert item["schedule_reason"] == "SCHEDULED"
    assert item["bound_domain_count"] == 1
    assert item["active_bound_domain_count"] == 1

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(2)))
        )
        summary = await app.state.source_scheduler.run_once()

    assert summary["scheduled_created"] == 1
    assert summary["scheduled_executed"] == 1
    async with app.state.session_factory() as session:
        job = await session.scalar(select(IngestionJob))
        assert job is not None
        assert job.status == "COMPLETED"
        assert job.trigger_source == "SCHEDULER"
        assert job.raw_item_count == 2
        assert job.new_source_count == 2
        assert job.dispatched_count == 2
        assert job.error_message is None

        sources = (
            (
                await session.execute(
                    select(Source).order_by(Source.external_id)
                )
            )
            .scalars()
            .all()
        )
        assert [source_row.channel_id for source_row in sources] == [
            source["id"],
            source["id"],
        ]
        assert all(
            source_row.source_kind == "RSS_ATOM"
            for source_row in sources
        )
        processing = (
            (
                await session.execute(
                    select(SourceDomainProcessing).order_by(
                        SourceDomainProcessing.evidence_source_id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(processing) == 2
        assert {row.domain_id for row in processing} == {"dom_ai"}
        assert {row.status for row in processing} == {"PENDING"}

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["active_job"] is None
    assert item["last_fetched_at"] is not None
    assert item["last_attempt_at"] is not None
    assert item["consecutive_failures"] == 0
    assert item["consecutive_empty_fetches"] == 0
    assert item["last_error"] is None


async def test_first_fetch_establishes_baseline_without_backfill(
    client, app
) -> None:
    source = await _create_rss_source(client)
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_baseline",
                name="Baseline Domain",
                is_active=True,
            )
        )
        await session.flush()
        session.add(
            DomainSource(
                domain_id="dom_baseline",
                data_source_id=source["id"],
            )
        )
        await session.commit()

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(2)))
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        job = await session.scalar(select(IngestionJob))
        assert job is not None
        assert job.new_source_count == 2
        assert job.dispatched_count == 0
        processing = (
            await session.execute(select(SourceDomainProcessing))
        ).scalars().all()
        assert processing == []
        subscription = await session.get(
            DomainSource, ("dom_baseline", source["id"])
        )
        assert subscription is not None
        assert subscription.baseline_completed_at is not None

    await _make_source_due(app, source["id"])
    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(3)))
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        job = (
            await session.execute(
                select(IngestionJob)
                .order_by(IngestionJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        assert job.new_source_count == 1
        assert job.dispatched_count == 1
        processing = (
            await session.execute(select(SourceDomainProcessing))
        ).scalars().all()
        assert len(processing) == 1
        assert processing[0].domain_id == "dom_baseline"


async def test_scheduled_web_monitor_adapter_ingests(
    client, app
) -> None:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "News monitor",
            "adapter_type": "WEB_MONITOR",
            "endpoint_or_query": "https://example.com/news",
            "adapter_config": {
                "item_selector": "article",
                "title_selector": "h2",
                "link_selector": "h2 a",
                "content_selector": "p",
            },
            "fetch_interval_sec": 21600,
        },
    )
    assert response.status_code == 200, response.text
    source = response.json()["data"]
    await _subscribe(
        app,
        source["id"],
        domain_id="dom_web",
        name="Web Domain",
    )

    html = (
        '<html><body><article><h2><a href="/article/1">'
        "Agent runtime</a></h2><p>Robots learn.</p></article></body></html>"
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/news").mock(
            return_value=Response(200, text=html)
        )
        summary = await app.state.source_scheduler.run_once()

    assert summary["scheduled_created"] == 1
    async with app.state.session_factory() as session:
        job = await session.scalar(select(IngestionJob))
        assert job is not None
        assert job.status == "COMPLETED"
        assert job.raw_item_count == 1
        assert job.new_source_count == 1
        record = await session.scalar(select(Source))
        assert record is not None
        assert record.source_kind == "WEB_MONITOR"
        assert record.channel_id == source["id"]
        assert record.url == "https://example.com/article/1"
        processing = await session.scalar(
            select(SourceDomainProcessing)
        )
        assert processing is not None
        assert processing.domain_id == "dom_web"


async def test_ingestion_failure_updates_source_state(client, app) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(return_value=Response(500))
        summary = await app.state.source_scheduler.run_once()

    assert summary["scheduled_created"] == 1
    async with app.state.session_factory() as session:
        job = await session.scalar(select(IngestionJob))
        assert job is not None
        assert job.status == "FAILED"
        assert "HTTP 500" in (job.error_message or "")
    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["consecutive_failures"] == 1
    assert "HTTP 500" in item["last_error"]
    assert item["last_attempt_at"] is not None
    assert item["last_fetched_at"] is None
    assert item["active_job"] is None


async def test_empty_fetches_accumulate_and_reset(client, app) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml([]))
        )
        for _ in range(3):
            await app.state.source_scheduler.run_once()
            async with app.state.session_factory() as session:
                row = await session.get(DataSource, source["id"])
                assert row is not None
                row.last_attempt_at = None
                await session.commit()

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["consecutive_empty_fetches"] == 3
    assert item["consecutive_failures"] == 0

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(1)))
        )
        await app.state.source_scheduler.run_once()

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["consecutive_empty_fetches"] == 0


async def test_cross_channel_duplicate_keeps_first_channel(
    client, app
) -> None:
    first = await _create_rss_source(
        client, name="First feed", endpoint="https://example.com/a.xml"
    )
    await _subscribe(app, first["id"])
    shared = [
        {
            "title": "Shared agent paper",
            "link": "https://example.com/shared",
            "description": "The same content from two feeds.",
            "guid": "shared-guid",
        }
    ]

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/a.xml").mock(
            return_value=Response(200, text=_rss_xml(shared))
        )
        await app.state.source_scheduler.run_once()

    second = await _create_rss_source(
        client, name="Second feed", endpoint="https://example.com/b.xml"
    )
    await _subscribe(app, second["id"])

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/b.xml").mock(
            return_value=Response(200, text=_rss_xml(shared))
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        job = (
            await session.execute(
                select(IngestionJob)
                .order_by(IngestionJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert job.new_source_count == 0
    assert job.dispatched_count == 0
    async with app.state.session_factory() as session:
        sources = (
            (await session.execute(select(Source))).scalars().all()
        )
        assert len(sources) == 1
        assert sources[0].channel_id == first["id"]
        assert sources[0].external_id == "shared-guid"
        processing = (
            (
                await session.execute(
                    select(SourceDomainProcessing)
                )
            )
            .scalars()
            .all()
        )
        assert len(processing) == 1


async def test_unchanged_content_does_not_reset_done_processing(
    client, app
) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(2)))
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        await session.execute(
            SourceDomainProcessing.__table__.update().values(
                status="DONE", attempts=1
            )
        )
        await session.commit()

    await _make_source_due(app, source["id"])
    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(2)))
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        job = (
            await session.execute(
                select(IngestionJob)
                .order_by(IngestionJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        assert job.new_source_count == 0
        assert job.dispatched_count == 0
        statuses = (
            (
                await session.execute(
                    select(SourceDomainProcessing.status)
                )
            )
            .scalars()
            .all()
        )
        assert statuses == ["DONE", "DONE"]

    changed_items = _feed_items(2)
    changed_items[0]["description"] = "A completely new summary"
    await _make_source_due(app, source["id"])
    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(changed_items))
        )
        await app.state.source_scheduler.run_once()

    async with app.state.session_factory() as session:
        job = (
            await session.execute(
                select(IngestionJob)
                .order_by(IngestionJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        assert job.dispatched_count == 1
        statuses = (
            (
                await session.execute(
                    select(SourceDomainProcessing.status).order_by(
                        SourceDomainProcessing.evidence_source_id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert sorted(statuses) == ["DONE", "PENDING"]


async def test_busy_source_blocks_config_changes_and_delete(
    client, app
) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])
    async with app.state.session_factory() as session:
        session.add(
            IngestionJob(
                id="job_busy",
                data_source_id=source["id"],
                trigger_source="SCHEDULER",
                status="PENDING",
            )
        )
        await session.commit()

    response = await client.patch(
        f"/api/v1/data-sources/{source['id']}",
        json={"endpoint_or_query": "https://example.com/next.xml"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == 40901

    response = await client.patch(
        f"/api/v1/data-sources/{source['id']}",
        json={"fetch_interval_sec": 3600},
    )
    assert response.status_code == 409

    response = await client.patch(
        f"/api/v1/data-sources/{source['id']}",
        json={"name": "Busy but renamed"},
    )
    assert response.status_code == 200
    assert response.json()["data"]["name"] == "Busy but renamed"

    response = await client.delete(
        f"/api/v1/data-sources/{source['id']}"
    )
    assert response.status_code == 409
    assert response.json()["code"] == 40901


async def test_delete_source_keeps_evidence_and_nulls_channel(
    client, app
) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])
    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_evidence",
                channel_id=source["id"],
                source_kind="RSS_ATOM",
                external_id="evidence-1",
                title="Evidence",
                url="https://example.com/evidence",
                raw_content_hash="hash",
                raw_excerpt="Excerpt",
            )
        )
        await session.flush()
        session.add(
            SourceDomainProcessing(
                evidence_source_id="src_evidence",
                domain_id="dom_ai",
                status="DONE",
            )
        )
        session.add(
            IngestionJob(
                id="job_done",
                data_source_id=source["id"],
                trigger_source="SCHEDULER",
                status="COMPLETED",
            )
        )
        await session.commit()

    response = await client.delete(
        f"/api/v1/data-sources/{source['id']}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["deleted_subscription_count"] == 1

    async with app.state.session_factory() as session:
        assert (
            await session.get(DataSource, source["id"]) is None
        )
        evidence = await session.get(Source, "src_evidence")
        assert evidence is not None
        assert evidence.channel_id is None
        processing = await session.get(
            SourceDomainProcessing, ("src_evidence", "dom_ai")
        )
        assert processing is not None
        assert processing.status == "DONE"
        assert (
            await session.scalar(
                select(func.count())
                .select_from(DomainSource)
                .where(DomainSource.data_source_id == source["id"])
            )
            == 0
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(IngestionJob)
                .where(IngestionJob.data_source_id == source["id"])
            )
            == 0
        )


async def test_scheduler_creates_and_runs_due_jobs(client, app) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(1)))
        )
        summary = await app.state.source_scheduler.run_once()

    assert summary["scheduled_created"] == 1
    assert summary["scheduled_executed"] == 1
    async with app.state.session_factory() as session:
        job = await session.scalar(select(IngestionJob))
        assert job is not None
        assert job.trigger_source == "SCHEDULER"
        assert job.status == "COMPLETED"
        assert job.raw_item_count == 1
        assert job.new_source_count == 1

    summary = await app.state.source_scheduler.run_once()
    assert summary["scheduled_created"] == 0
    assert await _job_count(app) == 1


async def test_scheduler_respects_retry_backoff(client, app) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])
    async with app.state.session_factory() as session:
        row = await session.get(DataSource, source["id"])
        assert row is not None
        row.last_attempt_at = utcnow() - timedelta(seconds=60)
        row.consecutive_failures = 1
        await session.commit()

    summary = await app.state.source_scheduler.run_once()
    assert summary["scheduled_created"] == 0

    async with app.state.session_factory() as session:
        row = await session.get(DataSource, source["id"])
        assert row is not None
        row.last_attempt_at = utcnow() - timedelta(seconds=301)
        await session.commit()

    with respx.mock(assert_all_called=False) as mock:
        mock.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml(_feed_items(1)))
        )
        summary = await app.state.source_scheduler.run_once()
    assert summary["scheduled_created"] == 1
    assert summary["scheduled_executed"] == 1


async def test_recovery_resets_running_jobs(client, app) -> None:
    source = await _create_rss_source(client)
    await _subscribe(app, source["id"])
    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_running",
                channel_id=source["id"],
                source_kind="RSS_ATOM",
                title="Running evidence",
                raw_content_hash="hash-running",
                raw_excerpt="Excerpt",
            )
        )
        await session.flush()
        session.add(
            IngestionJob(
                id="job_running",
                data_source_id=source["id"],
                trigger_source="SCHEDULER",
                status="RUNNING",
                started_at=utcnow(),
            )
        )
        session.add(
            SourceDomainProcessing(
                evidence_source_id="src_running",
                domain_id="dom_ai",
                status="RUNNING",
            )
        )
        await session.commit()

    await app.state.data_source_service.recover_interrupted_jobs()

    async with app.state.session_factory() as session:
        job = await session.get(IngestionJob, "job_running")
        assert job is not None
        assert job.status == "PENDING"
        assert job.started_at is None
        processing = await session.get(
            SourceDomainProcessing, ("src_running", "dom_ai")
        )
        assert processing is not None
        assert processing.status == "PENDING"


async def test_fetch_due_sources_capability_is_scheduler_only(
    client, app
) -> None:
    capability = app.state.capability_registry.get("fetch_due_sources")
    assert capability is not None
    assert "SCHEDULER" in capability.spec.triggers
    assert capability.spec.effect == "WRITE_AUTO"
    tool_names = {
        tool["function"]["name"]
        for tool in app.state.tool_registry.tool_schemas()
    }
    assert "fetch_due_sources" not in tool_names


async def test_job_not_found(client) -> None:
    response = await client.get(
        "/api/v1/data-sources/jobs/job_missing"
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40402


async def test_manual_trigger_endpoint_is_removed(client) -> None:
    source = await _create_rss_source(client)
    response = await client.post(
        f"/api/v1/data-sources/{source['id']}/trigger"
    )
    assert response.status_code in {404, 405}


async def test_source_category_defaults_and_override(client) -> None:
    official = await _create_rss_source(
        client,
        name="OpenAI News",
        endpoint="https://openai.com/news/rss.xml",
    )
    assert official["source_category"] == "OFFICIAL"
    assert official["authority_tier"] == "PRIMARY"
    assert official["topics"] == []

    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "My community feed",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": "https://example.com/community.xml",
            "adapter_config": {},
            "source_category": "COMMUNITY",
            "authority_tier": "PRIMARY",
            "topics": ["agents", "tooling"],
        },
    )
    assert response.status_code == 200, response.text
    community = response.json()["data"]
    assert community["source_category"] == "COMMUNITY"
    assert community["authority_tier"] == "PRIMARY"
    assert community["topics"] == ["agents", "tooling"]

    response = await client.patch(
        f"/api/v1/data-sources/{official['id']}",
        json={"source_category": "MEDIA"},
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["source_category"] == "MEDIA"
    assert updated["authority_tier"] == "NORMAL"
    assert updated["auto_managed"] is False


async def test_unbound_source_schedule_reason_can_be_pool_only(
    client, app
) -> None:
    await _create_rss_source(client)
    app.state.settings.source_pool_fetch_all_active = True

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["scheduled"] is True
    assert item["schedule_reason"] == "POOL_ONLY"


async def test_release_feed_records_release_level_and_mentions(
    client, app
) -> None:
    release_url = "https://github.com/acme/tool/releases.atom"
    source = await _create_rss_source(
        client,
        name="Tool Releases",
        endpoint=release_url,
    )
    assert source["source_category"] == "CODE"
    await _subscribe(app, source["id"])

    feed = _rss_xml(
        [
            {
                "title": "Agent v1.2.3",
                "link": "https://github.com/acme/tool/releases/tag/v1.2.3",
                "description": "Patch release for agents.",
                "guid": "release-123",
            }
        ]
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get(release_url).mock(
            return_value=Response(200, text=feed)
        )
        summary = await app.state.source_scheduler.run_once()
    assert summary["scheduled_executed"] == 1

    async with app.state.session_factory() as session:
        evidence = await session.scalar(select(Source))
        assert evidence is not None
        assert evidence.release_level == "PATCH"
        mention = await session.get(
            SourceMention, (evidence.id, source["id"])
        )
        assert mention is not None
