from __future__ import annotations

import json

import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from app.db.models import (
    BackgroundJob,
    Entity,
    Relation,
    Source,
    SourceDomainProcessing,
)
from tests.test_extraction import (
    FakeExtractionRouter,
    _extraction,
    _relevance,
    _service,
)
from tests.test_orphan_resolver import _bridge_plan

DOMAIN_ID = "dom_admission"
SOURCE_ID = "src_admission"
EXCERPT = (
    "GRPO is a reinforcement learning algorithm. "
    "GRPO was evaluated on MATH-500."
)


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        # The API creates the domain root in normal flows; this test seeds
        # the queue directly to keep the focus on admission.
        from app.db.models import SeedDomain

        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Admission Domain",
                description="候选知识测试。",
                is_active=True,
            )
        )
        session.add(
            Source(
                id=SOURCE_ID,
                source_kind="ARXIV",
                external_id="2601.09999",
                title="GRPO evaluated on MATH-500",
                url="https://arxiv.org/abs/2601.09999",
                raw_content_hash="hash-admission",
                raw_excerpt=EXCERPT,
            )
        )
        await session.flush()
        session.add(
            SourceDomainProcessing(
                evidence_source_id=SOURCE_ID,
                domain_id=DOMAIN_ID,
            )
        )
        await session.commit()


async def test_extraction_candidates_require_user_admission(
    running_app, client
) -> None:
    app = running_app
    await _seed(app)
    router = FakeExtractionRouter([_relevance(), _extraction()])
    summary = await _service(app, router).run_pending()
    assert summary["done"] == 1

    async with app.state.session_factory() as session:
        entities = (
            await session.execute(select(Entity))
        ).scalars().all()
        relations = (
            await session.execute(select(Relation))
        ).scalars().all()
    assert {entity.status for entity in entities} == {
        "PENDING_ADMISSION"
    }
    assert {relation.status for relation in relations} == {
        "PENDING_ADMISSION"
    }

    response = await client.get(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates"
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["counts"]["entities"] == 2
    assert data["counts"]["relations"] == 1
    assert {item["kind"] for item in data["items"]} == {
        "ENTITY",
        "RELATION",
    }
    assert {item["trust"] for item in data["items"]} == {"FACT"}
    assert all(
        item["integration"]["status"] == "NOT_STARTED"
        for item in data["items"]
    )

    entity_ids = [
        item["id"]
        for item in data["items"]
        if item["kind"] == "ENTITY"
    ]
    relation_ids = [
        item["id"]
        for item in data["items"]
        if item["kind"] == "RELATION"
    ]
    accepted = await client.post(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates/accept",
        json={
            "entity_ids": entity_ids,
            "relation_ids": relation_ids,
        },
    )
    assert accepted.status_code == 200, accepted.text
    assert set(accepted.json()["data"]["accepted_entity_ids"]) == set(
        entity_ids
    )

    async with app.state.session_factory() as session:
        entities = (
            await session.execute(select(Entity))
        ).scalars().all()
        relations = (
            await session.execute(select(Relation))
        ).scalars().all()
    assert {entity.status for entity in entities} == {"VERIFIED"}
    assert {relation.status for relation in relations} == {"VERIFIED"}

    graph = await client.get(
        "/api/v1/graph", params={"domain_id": DOMAIN_ID}
    )
    assert graph.status_code == 200, graph.text
    graph_data = graph.json()["data"]
    assert {node["id"] for node in graph_data["nodes"]} == set(
        entity_ids
    )
    assert {edge["id"] for edge in graph_data["edges"]} == set(
        relation_ids
    )


async def test_accepting_orphan_enqueues_graph_bridge_and_creates_dashed_path(
    running_app, client
) -> None:
    app = running_app
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add_all(
            [
                Entity(
                    id="ent_adm_anchor_rl",
                    domain_id=DOMAIN_ID,
                    name="Reinforcement Learning",
                    normalized_name="reinforcementlearning",
                    entity_type="CONCEPT",
                    status="VERIFIED",
                    is_orphan=False,
                ),
                Entity(
                    id="ent_adm_anchor_math",
                    domain_id=DOMAIN_ID,
                    name="MATH-500",
                    normalized_name="math500",
                    entity_type="BENCHMARK",
                    status="VERIFIED",
                    is_orphan=False,
                ),
                Relation(
                    id="rel_adm_anchor",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_adm_anchor_rl",
                    target_entity_id="ent_adm_anchor_math",
                    relation_type="EVALUATED_ON",
                    status="VERIFIED",
                    is_inferred=False,
                ),
            ]
        )
        await session.commit()

    router = FakeExtractionRouter(
        [_relevance(), _extraction(include_relation=False)]
    )
    await _service(app, router).run_pending()
    await app.state.graph_completion_scheduler.stop()
    app.state.graph_completion_service._orphan_resolver._provider_router = (
        FakeExtractionRouter([], orphan_responses=[_bridge_plan()])
    )

    response = await client.get(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates"
    )
    entity_ids = [
        item["id"]
        for item in response.json()["data"]["items"]
        if item["kind"] == "ENTITY"
    ]
    assert len(entity_ids) == 1

    accepted = await client.post(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates/accept",
        json={"entity_ids": entity_ids, "relation_ids": []},
    )
    assert accepted.status_code == 200, accepted.text
    payload = accepted.json()["data"]
    assert payload["bridge_entity_count"] == 1
    job_id = payload["bridge_job_id"]
    assert job_id

    summary = await app.state.graph_completion_service.run_pending()
    assert summary["completed"] == 1

    async with app.state.session_factory() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job is not None
        assert job.status == "COMPLETED"
        assert job.job_type == "GRAPH_BRIDGE"
        inferred_relations = (
            await session.execute(
                select(Relation).where(
                    Relation.domain_id == DOMAIN_ID,
                    Relation.is_inferred.is_(True),
                )
            )
        ).scalars().all()
        inferred_entities = (
            await session.execute(
                select(Entity).where(
                    Entity.domain_id == DOMAIN_ID,
                    Entity.is_inferred.is_(True),
                )
            )
        ).scalars().all()
        orphan = await session.get(Entity, entity_ids[0])
    assert orphan is not None
    assert orphan.is_orphan is False
    assert inferred_relations
    assert inferred_entities
    assert all(relation.status == "VERIFIED" for relation in inferred_relations)


async def test_rejecting_entity_removes_pending_edges(
    running_app, client
) -> None:
    app = running_app
    await _seed(app)
    router = FakeExtractionRouter([_relevance(), _extraction()])
    await _service(app, router).run_pending()

    response = await client.get(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates"
    )
    data = response.json()["data"]
    entity_ids = [
        item["id"]
        for item in data["items"]
        if item["kind"] == "ENTITY"
    ]
    relation_ids = [
        item["id"]
        for item in data["items"]
        if item["kind"] == "RELATION"
    ]
    rejected = await client.post(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates/reject",
        json={"entity_ids": entity_ids[:1], "relation_ids": []},
    )
    assert rejected.status_code == 200, rejected.text
    rejected_data = rejected.json()["data"]
    assert set(rejected_data["rejected_entity_ids"]) == set(
        entity_ids[:1]
    )
    # The deleted entity's pending edges are reported as rejected even
    # though they were not part of the request payload.
    assert set(rejected_data["rejected_relation_ids"]) == set(
        relation_ids
    )

    async with app.state.session_factory() as session:
        remaining_entities = (
            await session.execute(select(Entity))
        ).scalars().all()
        remaining_relations = (
            await session.execute(select(Relation))
        ).scalars().all()
    assert len(remaining_entities) == len(entity_ids) - 1
    assert remaining_relations == []


async def test_repair_no_anchor_jobs_requeues_only_once(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    await app.state.graph_completion_scheduler.stop()
    async with app.state.session_factory() as session:
        session.add(
            BackgroundJob(
                id="job_legacy_no_anchor",
                job_type="GRAPH_BRIDGE",
                status="COMPLETED",
                domain_id=DOMAIN_ID,
                trigger_source="EVENT",
                input_json=json.dumps(
                    {
                        "domain_id": DOMAIN_ID,
                        "entity_ids": ["ent_legacy_orphan"],
                        "mode": "BRIDGE",
                    }
                ),
                progress_json=json.dumps(
                    {
                        "stage": "COMPLETED",
                        "percent": 100,
                        "result": {"no_anchor": 1},
                    }
                ),
            )
        )
        await session.commit()

    service = app.state.graph_completion_service
    assert await service.repair_no_anchor_jobs() == 1

    async with app.state.session_factory() as session:
        job = await session.get(BackgroundJob, "job_legacy_no_anchor")
        assert job is not None
        assert job.status == "PENDING"
        payload = json.loads(job.input_json)
        assert payload["root_anchor_retry"] is True
        progress = json.loads(job.progress_json)
        assert progress["stage"] == "QUEUED"

    # The retry flag prevents a second startup from requeueing the same job.
    assert await service.repair_no_anchor_jobs() == 0
