from __future__ import annotations

from xml.sax.saxutils import escape

import pytest
import respx
from asgi_lifespan import LifespanManager
from httpx import Response
from sqlalchemy import func, select

from app.db.models import (
    BackgroundJob,
    Entity,
    IngestionJob,
    Relation,
    Source,
    SourceDomainProcessing,
)
from app.errors import ProviderConnectionError
from tests.helpers import create_domain_direct
from tests.test_extraction import (
    FakeExtractionRouter,
    _extraction,
    _relevance,
    _service,
)

FEED_URL = "https://example.com/refresh-feed.xml"
EXCERPT = (
    "GRPO is a reinforcement learning algorithm. "
    "GRPO was evaluated on MATH-500."
)


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


def _rss_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel><title>Refresh Feed</title>'
        "<item>"
        "<title>GRPO evaluated on MATH-500</title>"
        f"<link>{escape('https://example.com/articles/grpo')}</link>"
        f"<guid isPermaLink=\"true\">{escape('guid-grpo')}</guid>"
        f"<description>{escape(EXCERPT)}</description>"
        "<pubDate>Tue, 02 Dec 2025 09:00:00 GMT</pubDate>"
        "</item>"
        "</channel></rss>"
    )


def _rss_xml_many(count: int) -> str:
    entries = []
    for index in range(count):
        excerpt = f"{EXCERPT} Variant {index}."
        entries.append(
            "<item>"
            f"<title>GRPO paper {index}</title>"
            f"<link>{escape(f'https://example.com/articles/grpo-{index}')}</link>"
            f"<guid isPermaLink=\"true\">{escape(f'guid-grpo-{index}')}</guid>"
            f"<description>{escape(excerpt)}</description>"
            "<pubDate>Tue, 02 Dec 2025 09:00:00 GMT</pubDate>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel><title>Refresh Feed</title>'
        + "".join(entries)
        + "</channel></rss>"
    )


async def _create_source(client) -> dict:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Refresh RSS",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": FEED_URL,
            "adapter_config": {},
            "fetch_interval_sec": 21600,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _create_domain(
    app, name: str, channel_ids: list[str]
) -> dict:
    return await create_domain_direct(
        app,
        name=name,
        channel_ids=channel_ids,
        is_active=True,
    )


class NoModelRouter:
    async def resolve_runtime(self, selection):
        raise ProviderConnectionError("没有可用的后台模型。")


async def _baseline_fetch(app) -> None:
    summary = await app.state.data_source_service.run_due_sources()
    assert summary["scheduled_executed"] == 1


async def test_refresh_backfills_baseline_and_queues_candidates(
    client, running_app
) -> None:
    app = running_app
    with respx.mock:
        respx.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml())
        )
        source = await _create_source(client)
        target = await _create_domain(
            app, "Refresh Target", [source["id"]]
        )
        other = await _create_domain(
            app, "Refresh Other", [source["id"]]
        )
        await _baseline_fetch(app)

        # The scheduled baseline fetch stores the item but deliberately
        # dispatches nothing for either domain.
        async with app.state.session_factory() as session:
            assert int(
                await session.scalar(
                    select(func.count()).select_from(Source)
                )
                or 0
            ) == 1
            assert int(
                await session.scalar(
                    select(func.count()).select_from(
                        SourceDomainProcessing
                    )
                )
                or 0
            ) == 0
            session.add(
                Entity(
                    id="ent_math",
                    domain_id=target["id"],
                    name="MATH-500",
                    normalized_name="math500",
                    entity_type="BENCHMARK",
                    status="VERIFIED",
                )
            )
            await session.commit()

        router = FakeExtractionRouter([_relevance(), _extraction()])
        app.state.domain_refresh_service._extraction = _service(
            app, router, runs=1
        )

        first = await client.post(
            f"/api/v1/domains/{target['id']}/refresh"
        )
        assert first.status_code == 200, first.text
        first_job = first.json()["data"]
        assert first_job["status"] == "PENDING"

        # A second click while the job is queued is idempotent.
        second = await client.post(
            f"/api/v1/domains/{target['id']}/refresh"
        )
        assert second.status_code == 200, second.text
        assert second.json()["data"]["job_id"] == first_job["job_id"]

        status = await app.state.domain_refresh_service.run_job(
            first_job["job_id"]
        )
        assert status == "COMPLETED"

        async with app.state.session_factory() as session:
            job = await session.get(
                BackgroundJob, first_job["job_id"]
            )
            assert job is not None
            assert job.status == "COMPLETED"
            assert job.result_json is not None
            processing = (
                (
                    await session.execute(
                        select(SourceDomainProcessing).where(
                            SourceDomainProcessing.domain_id
                            == target["id"]
                        )
                    )
                )
                .scalars()
                .all()
            )
            other_processing = (
                (
                    await session.execute(
                        select(SourceDomainProcessing).where(
                            SourceDomainProcessing.domain_id
                            == other["id"]
                        )
                    )
                )
                .scalars()
                .all()
            )
            ingestion = (
                (
                    await session.execute(
                        select(IngestionJob).where(
                            IngestionJob.refresh_domain_id
                            == target["id"]
                        )
                    )
                )
                .scalars()
                .all()
            )
            entities = (
                (
                    await session.execute(
                        select(Entity).where(
                            Entity.domain_id == target["id"],
                            Entity.is_root.is_(False),
                        )
                    )
                )
                .scalars()
                .all()
            )
            relations = (
                (
                    await session.execute(
                        select(Relation).where(
                            Relation.domain_id == target["id"]
                        )
                    )
                )
                .scalars()
                .all()
            )

        assert len(ingestion) == 1
        assert ingestion[0].trigger_source == "MANUAL"
        assert ingestion[0].status == "COMPLETED"
        assert len(processing) == 1
        assert processing[0].status == "DONE"
        assert other_processing == []
        assert {entity.status for entity in entities} == {
            "PENDING_ADMISSION",
            "VERIFIED",
        }
        assert {relation.status for relation in relations} == {
            "PENDING_ADMISSION"
        }

        domains = await client.get("/api/v1/domains")
        assert domains.status_code == 200, domains.text
        target_card = next(
            item
            for item in domains.json()["data"]["items"]
            if item["id"] == target["id"]
        )
        assert target_card["refresh_job"]["status"] == "COMPLETED"
        assert target_card["pending_admission_entity_count"] == 1
        assert target_card["pending_admission_relation_count"] == 1
        assert target_card["pending_processing_count"] == 0

        candidates = await client.get(
            f"/api/v1/domains/{target['id']}/knowledge-candidates"
        )
        assert candidates.status_code == 200, candidates.text
        data = candidates.json()["data"]
        assert data["counts"]["entities"] == 1
        assert data["counts"]["relations"] == 1
        relation_item = next(
            item
            for item in data["items"]
            if item["kind"] == "RELATION"
        )
        assert relation_item["source_is_existing"] is False
        assert relation_item["target_is_existing"] is True
        entity_item = next(
            item
            for item in data["items"]
            if item["kind"] == "ENTITY"
        )
        assert entity_item["anchor_names"] == ["MATH-500"]
        assert entity_item["pending_relation_count"] == 1

        accepted = await client.post(
            f"/api/v1/domains/{target['id']}/knowledge-candidates/accept",
            json={
                "entity_ids": [entity_item["id"]],
                "relation_ids": [relation_item["id"]],
            },
        )
        assert accepted.status_code == 200, accepted.text
        graph = await client.get(
            "/api/v1/graph", params={"domain_id": target["id"]}
        )
        assert graph.status_code == 200, graph.text
        graph_data = graph.json()["data"]
        assert {
            "GRPO",
            "MATH-500",
            "Refresh Target",
        }.issubset(
            {node["name"] for node in graph_data["nodes"]}
        )
        assert len(graph_data["edges"]) == 1


async def test_refresh_requires_active_sources(
    client, running_app
) -> None:
    app = running_app
    empty = await _create_domain(app, "No Source Domain", [])
    response = await client.post(
        f"/api/v1/domains/{empty['id']}/refresh"
    )
    assert response.status_code == 422
    assert response.json()["code"] == 42206

    with respx.mock:
        respx.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml())
        )
        source = await _create_source(client)
        domain = await _create_domain(
            app, "Paused Domain", [source["id"]]
        )
        paused = await client.patch(
            f"/api/v1/domains/{domain['id']}",
            json={"is_active": False},
        )
        assert paused.status_code == 200, paused.text
        response = await client.post(
            f"/api/v1/domains/{domain['id']}/refresh"
        )
        assert response.status_code == 409
        assert response.json()["code"] == 40905


async def test_refresh_caps_dispatched_items_per_source(
    client, running_app
) -> None:
    app = running_app
    with respx.mock:
        respx.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml_many(4))
        )
        source = await _create_source(client)
        domain = await _create_domain(
            app, "Capped Domain", [source["id"]]
        )
        refresh_settings = app.state.settings.model_copy(
            update={
                "domain_refresh_items_per_source": 2,
                "domain_refresh_analysis_limit": 2,
            }
        )
        app.state.domain_refresh_service._settings = refresh_settings
        app.state.domain_refresh_service._data_sources._settings = (
            refresh_settings
        )
        router = FakeExtractionRouter(
            [
                _relevance(),
                _extraction(),
                _relevance(),
                _extraction(),
            ]
        )
        app.state.domain_refresh_service._extraction = _service(
            app, router, runs=1
        )
        response = await client.post(
            f"/api/v1/domains/{domain['id']}/refresh"
        )
        assert response.status_code == 200, response.text
        job_id = response.json()["data"]["job_id"]
        status = await app.state.domain_refresh_service.run_job(job_id)
        assert status == "COMPLETED"

        async with app.state.session_factory() as session:
            processing = (
                (
                    await session.execute(
                        select(SourceDomainProcessing).where(
                            SourceDomainProcessing.domain_id
                            == domain["id"]
                        )
                    )
                )
                .scalars()
                .all()
            )
            job = await session.get(BackgroundJob, job_id)
        assert len(processing) == 2
        assert {row.status for row in processing} == {"DONE"}
        assert job is not None
        assert job.result_json is not None


async def test_refresh_reports_missing_background_model(
    client, running_app
) -> None:
    app = running_app
    with respx.mock:
        respx.get(FEED_URL).mock(
            return_value=Response(200, text=_rss_xml())
        )
        source = await _create_source(client)
        domain = await _create_domain(
            app, "No Model Domain", [source["id"]]
        )
        app.state.domain_refresh_service._extraction = _service(
            app, NoModelRouter(), runs=1
        )
        response = await client.post(
            f"/api/v1/domains/{domain['id']}/refresh"
        )
        assert response.status_code == 200, response.text
        job_id = response.json()["data"]["job_id"]
        status = await app.state.domain_refresh_service.run_job(job_id)
        assert status == "FAILED"

        job = await client.get(f"/api/v1/background-jobs/{job_id}")
        assert job.status_code == 200, job.text
        data = job.json()["data"]
        assert data["status"] == "FAILED"
        assert "模型" in (data["error_message"] or "")
