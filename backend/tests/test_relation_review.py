from __future__ import annotations

import json
from datetime import timedelta

import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    Entity,
    EvidenceLink,
    Relation,
    SeedDomain,
    Source,
)

DOMAIN_ID = "dom_review"
SOURCE_ID = "src_review"


class FakeReviewRouter:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    async def chat_with_tools(
        self,
        *,
        messages,
        tools,
        temperature=0.2,
        selection=None,
        model=None,
    ):
        system = (
            str(messages[0].get("content", "")) if messages else ""
        )
        assert "图谱关系复核专家" in system
        self.calls.append(
            {
                "messages": messages,
                "temperature": temperature,
                "selection": selection,
            }
        )
        if not self.responses:
            raise AssertionError("没有更多脚本化响应")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return {
            "content": json.dumps(response, ensure_ascii=False),
            "tool_calls": [],
            "finish_reason": "stop",
            "usage": None,
        }


def _replacement(
    *,
    middle: str = "Knowledge Graph",
    keep_direct: bool = False,
    source: str = "Agent Memory",
    target: str = "Vector Store",
) -> dict:
    if keep_direct:
        return {
            "keep_direct": True,
            "replacement_path": [],
            "inference_rationale": "直接边仍然最准确。",
        }
    return {
        "keep_direct": False,
        "replacement_path": [
            {
                "source_name": source,
                "relation_type": "DEPENDS_ON",
                "target_name": middle,
                "rationale": "记忆系统依赖知识图谱组织信息。",
            },
            {
                "source_name": middle,
                "relation_type": "USES",
                "target_name": target,
                "rationale": "知识图谱采用向量存储检索。",
            },
        ],
        "inference_rationale": (
            "直接边省略了知识图谱这一中间层，"
            "两跳路径更能解释记忆与向量存储的关系。"
        ),
    }


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


async def _seed(
    app,
    *,
    direct_proposer: str = "ATLAS_ENRICHMENT",
    with_evidence_link: bool = False,
    with_new_neighbor: bool = False,
) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Agent Memory",
                description="智能体记忆与检索。",
                is_active=True,
            )
        )
        await session.flush()
        if with_evidence_link:
            session.add(
                Source(
                    id=SOURCE_ID,
                    source_kind="RSS_ATOM",
                    title="Memory architecture",
                    raw_content_hash="hash-review",
                    raw_excerpt=(
                        "Agent memory depends on vector storage."
                    ),
                )
            )
            await session.flush()
        session.add_all(
            [
                Entity(
                    id="ent_a",
                    domain_id=DOMAIN_ID,
                    name="Agent Memory",
                    normalized_name="agentmemory",
                    entity_type="CONCEPT",
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_f",
                    domain_id=DOMAIN_ID,
                    name="Vector Store",
                    normalized_name="vectorstore",
                    entity_type="TECHNIQUE",
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_d",
                    domain_id=DOMAIN_ID,
                    name="Knowledge Graph",
                    normalized_name="knowledgegraph",
                    entity_type="CONCEPT",
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Relation(
                    id="rel_direct",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_a",
                    target_entity_id="ent_f",
                    relation_type="DEPENDS_ON",
                    is_inferred=True,
                    inference_rationale=(
                        "记忆系统通常需要向量存储。"
                    ),
                    proposed_by=direct_proposer,
                    confidence_score=0.0,
                    status="VERIFIED",
                ),
                Relation(
                    id="rel_fact_ad",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_a",
                    target_entity_id="ent_d",
                    relation_type="USES",
                    is_inferred=False,
                    proposed_by="EXTRACTION",
                    confidence_score=0.9,
                    status="VERIFIED",
                ),
            ]
        )
        if with_new_neighbor:
            session.add(
                Entity(
                    id="ent_new",
                    domain_id=DOMAIN_ID,
                    name="Episodic Memory",
                    normalized_name="episodicmemory",
                    entity_type="CONCEPT",
                    is_inferred=True,
                    proposed_by="USER_DIALOGUE",
                    status="VERIFIED",
                )
            )
            await session.flush()
            session.add(
                Relation(
                    id="rel_fact_an",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_a",
                    target_entity_id="ent_new",
                    relation_type="USES",
                    is_inferred=False,
                    proposed_by="EXTRACTION",
                    confidence_score=0.9,
                    status="VERIFIED",
                )
            )
        if with_evidence_link:
            session.add(
                EvidenceLink(
                    id="ev_direct",
                    target_type="RELATION",
                    target_id="rel_direct",
                    source_id=SOURCE_ID,
                    evidence_quote=(
                        "Agent memory depends on vector storage."
                    ),
                )
            )
        await session.commit()


async def _relation(app, relation_id: str) -> Relation | None:
    async with app.state.session_factory() as session:
        return await session.get(Relation, relation_id)


async def _job(app, job_id: str) -> BackgroundJob | None:
    async with app.state.session_factory() as session:
        return await session.get(BackgroundJob, job_id)


def _use_router(app, router) -> None:
    app.state.relation_review_service._provider_router = router


async def test_review_replaces_direct_edge(client, app) -> None:
    await _seed(app)
    router = FakeReviewRouter(
        [_replacement(), _replacement(keep_direct=True)]
    )
    _use_router(app, router)

    summary = await app.state.relation_review_service.review_domain(
        DOMAIN_ID
    )
    assert summary["examined"] == 2
    assert summary["replaced"] == 1
    assert summary["created_relations"] == 2
    assert summary["kept"] == 1

    direct = await _relation(app, "rel_direct")
    assert direct is not None
    assert direct.superseded_at is not None
    assert direct.superseded_by_relation_id is not None

    async with app.state.session_factory() as session:
        inferred = (
            await session.execute(
                select(Relation).where(
                    Relation.domain_id == DOMAIN_ID,
                    Relation.is_inferred.is_(True),
                    Relation.superseded_at.is_(None),
                )
            )
        ).scalars().all()
    assert {edge.relation_type for edge in inferred} == {
        "DEPENDS_ON",
        "USES",
    }
    assert all(
        edge.proposed_by == "ATLAS_BRIDGE" for edge in inferred
    )
    assert all(edge.is_inferred for edge in inferred)

    graph = await client.get(
        "/api/v1/graph", params={"domain_id": DOMAIN_ID}
    )
    assert graph.status_code == 200, graph.text
    edges = graph.json()["data"]["edges"]
    edge_ids = {edge["id"] for edge in edges}
    assert "rel_direct" not in edge_ids
    assert "rel_fact_ad" in edge_ids
    assert len(edges) == 3


async def test_review_keeps_direct_edge_when_model_is_uncertain(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    router = FakeReviewRouter(
        [_replacement(keep_direct=True), _replacement(keep_direct=True)]
    )
    _use_router(app, router)

    summary = await app.state.relation_review_service.review_domain(
        DOMAIN_ID
    )
    assert summary["examined"] == 2
    assert summary["kept"] == 2
    assert summary["replaced"] == 0

    direct = await _relation(app, "rel_direct")
    assert direct is not None
    assert direct.superseded_at is None
    assert direct.superseded_by_relation_id is None


async def test_review_replaces_evidence_backed_edge(
    running_app,
) -> None:
    app = running_app
    await _seed(app, with_evidence_link=True)
    router = FakeReviewRouter(
        [_replacement(), _replacement(keep_direct=True)]
    )
    _use_router(app, router)

    summary = await app.state.relation_review_service.review_domain(
        DOMAIN_ID
    )
    assert summary["examined"] == 2
    assert summary["replaced"] == 1
    assert len(router.calls) == 2

    direct = await _relation(app, "rel_direct")
    assert direct is not None
    assert direct.superseded_at is not None


async def test_review_replaces_user_proposed_edge(
    running_app,
) -> None:
    app = running_app
    await _seed(app, direct_proposer="USER_DIALOGUE")
    router = FakeReviewRouter(
        [_replacement(), _replacement(keep_direct=True)]
    )
    _use_router(app, router)

    summary = await app.state.relation_review_service.review_domain(
        DOMAIN_ID
    )
    assert summary["examined"] == 2
    assert summary["replaced"] == 1
    assert len(router.calls) == 2

    direct = await _relation(app, "rel_direct")
    assert direct is not None
    assert direct.superseded_at is not None


async def test_review_rejects_candidate_outside_neighborhood(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    router = FakeReviewRouter(
        [
            _replacement(middle="Imaginary Hub"),
            _replacement(keep_direct=True),
        ]
    )
    _use_router(app, router)

    summary = await app.state.relation_review_service.review_domain(
        DOMAIN_ID
    )
    assert summary["examined"] == 2
    assert summary["invalid"] == 1
    assert summary["replaced"] == 0

    direct = await _relation(app, "rel_direct")
    assert direct is not None
    assert direct.superseded_at is None


async def test_manual_api_enqueues_domain_relink_and_completes(
    client, app
) -> None:
    await _seed(app)
    response = await client.post(
        "/api/v1/graph/relink",
        json={"domain_id": DOMAIN_ID},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["queued"] is True
    assert payload["scope"] == "DOMAIN"
    assert payload["job_type"] == "GRAPH_BRIDGE"
    job_id = payload["job_id"]
    assert job_id

    duplicate = await client.post(
        "/api/v1/graph/relink",
        json={"domain_id": DOMAIN_ID},
    )
    assert duplicate.status_code == 200, duplicate.text
    duplicate_payload = duplicate.json()["data"]
    assert duplicate_payload["job_id"] == job_id
    assert duplicate_payload["queued"] is False

    router = FakeReviewRouter(
        [_replacement(), _replacement(keep_direct=True)]
    )
    _use_router(app, router)
    outcome = await app.state.graph_completion_service.run_job(
        job_id
    )
    assert outcome == "COMPLETED"

    job = await _job(app, job_id)
    assert job is not None
    assert job.status == "COMPLETED"
    assert job.result_json is not None
    result = json.loads(job.result_json)
    assert result["replaced"] == 1
    assert result["scope"] == "DOMAIN"

    direct = await _relation(app, "rel_direct")
    assert direct is not None
    assert direct.superseded_at is not None


async def test_neighborhood_relink_only_reviews_local_edges(
    client, app
) -> None:
    await _seed(app, with_new_neighbor=True)
    response = await client.post(
        "/api/v1/graph/relink",
        json={
            "domain_id": DOMAIN_ID,
            "entity_ids": ["ent_new"],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["scope"] == "NEIGHBORHOOD"
    assert payload["entity_count"] == 1

    router = FakeReviewRouter(
        [
            _replacement(middle="Episodic Memory"),
            _replacement(keep_direct=True),
            _replacement(keep_direct=True),
        ]
    )
    _use_router(app, router)
    outcome = await app.state.graph_completion_service.run_job(
        payload["job_id"]
    )
    assert outcome == "COMPLETED"

    job = await _job(app, payload["job_id"])
    assert job is not None
    assert job.status == "COMPLETED"
    assert job.result_json is not None
    result = json.loads(job.result_json)
    assert result["scope"] == "NEIGHBORHOOD"
    assert result["replaced"] == 1
    # The new neighbor itself has no orphan bridge work; the review only
    # examines edges within one hop, and the direct edge is one hop away.
    assert result["bridge"]["attempted"] == 1
    assert result["bridge"]["resolved"] == 0

    async with app.state.session_factory() as session:
        replacement = await session.scalar(
            select(Relation).where(
                Relation.source_entity_id == "ent_new",
                Relation.target_entity_id == "ent_f",
                Relation.relation_type == "USES",
            )
        )
    assert replacement is not None
    assert replacement.is_inferred is True
    assert replacement.proposed_by == "ATLAS_BRIDGE"


async def _add_domain_with_ai_edge(
    app, domain_id: str, suffix: str
) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=domain_id,
                name=f"Sweep {suffix}",
                is_active=True,
            )
        )
        await session.flush()
        left_id = f"ent_{suffix}_left"
        right_id = f"ent_{suffix}_right"
        session.add_all(
            [
                Entity(
                    id=left_id,
                    domain_id=domain_id,
                    name=f"Left {suffix}",
                    normalized_name=f"left{suffix}",
                    entity_type="CONCEPT",
                    status="VERIFIED",
                ),
                Entity(
                    id=right_id,
                    domain_id=domain_id,
                    name=f"Right {suffix}",
                    normalized_name=f"right{suffix}",
                    entity_type="TECHNIQUE",
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add(
            Relation(
                id=f"rel_{suffix}_ai",
                domain_id=domain_id,
                source_entity_id=left_id,
                target_entity_id=right_id,
                relation_type="DEPENDS_ON",
                is_inferred=True,
                proposed_by="ATLAS_ENRICHMENT",
                status="VERIFIED",
            )
        )
        await session.commit()


def _sweep_job(
    domain_id: str,
    *,
    status: str,
    finished_at,
    result: dict | None = None,
    trigger_source: str = "MANUAL",
) -> BackgroundJob:
    return BackgroundJob(
        id=f"job_{domain_id}_seed",
        job_type="GRAPH_BRIDGE",
        status=status,
        domain_id=domain_id,
        trigger_source=trigger_source,
        input_json=json.dumps(
            {
                "mode": "RELINK",
                "domain_id": domain_id,
                "entity_ids": [],
                "scope": "DOMAIN",
            }
        ),
        result_json=(
            json.dumps(result) if result is not None else None
        ),
        finished_at=finished_at,
    )


async def test_sweep_queues_changed_and_truncated_domains(
    running_app,
) -> None:
    app = running_app
    now = utcnow()
    await _add_domain_with_ai_edge(app, "dom_sweep_changed", "changed")
    await _add_domain_with_ai_edge(
        app, "dom_sweep_unchanged", "unchanged"
    )
    await _add_domain_with_ai_edge(
        app, "dom_sweep_truncated", "truncated"
    )
    await _add_domain_with_ai_edge(app, "dom_sweep_active", "active")
    async with app.state.session_factory() as session:
        session.add(
            _sweep_job(
                "dom_sweep_changed",
                status="COMPLETED",
                finished_at=now - timedelta(hours=1),
                result={"truncated": False},
            )
        )
        session.add(
            _sweep_job(
                "dom_sweep_unchanged",
                status="COMPLETED",
                finished_at=now + timedelta(hours=1),
                result={"truncated": False},
            )
        )
        session.add(
            _sweep_job(
                "dom_sweep_truncated",
                status="COMPLETED",
                finished_at=now + timedelta(hours=1),
                result={"truncated": True, "next_offset": 12},
            )
        )
        session.add(
            BackgroundJob(
                id="job_sweep_active_running",
                job_type="GRAPH_BRIDGE",
                status="PENDING",
                domain_id="dom_sweep_active",
                trigger_source="MANUAL",
                input_json=json.dumps(
                    {
                        "mode": "RELINK",
                        "domain_id": "dom_sweep_active",
                        "entity_ids": [],
                        "scope": "DOMAIN",
                    }
                ),
            )
        )
        await session.commit()

    summary = await app.state.graph_completion_service.sweep_stale_domains(
        limit=10
    )
    assert summary["queued"] == 2
    assert summary["due_domains"] == 2

    async with app.state.session_factory() as session:
        jobs = (
            (
                await session.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.trigger_source == "SCHEDULE",
                        BackgroundJob.status == "PENDING",
                    )
                )
            )
            .scalars()
            .all()
        )
    by_domain = {
        job.domain_id: json.loads(job.input_json) for job in jobs
    }
    assert set(by_domain) == {
        "dom_sweep_changed",
        "dom_sweep_truncated",
    }
    assert by_domain["dom_sweep_changed"]["offset"] == 0
    assert by_domain["dom_sweep_truncated"]["offset"] == 12
    assert by_domain["dom_sweep_truncated"]["scope"] == "DOMAIN"


async def test_sweep_includes_domains_with_fact_edges(
    running_app,
) -> None:
    app = running_app
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_sweep_facts_only",
                name="Facts Only",
                is_active=True,
            )
        )
        await session.flush()
        session.add_all(
            [
                Entity(
                    id="ent_facts_a",
                    domain_id="dom_sweep_facts_only",
                    name="Fact A",
                    normalized_name="facta",
                    entity_type="CONCEPT",
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_facts_b",
                    domain_id="dom_sweep_facts_only",
                    name="Fact B",
                    normalized_name="factb",
                    entity_type="TECHNIQUE",
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add(
            Relation(
                id="rel_facts_only",
                domain_id="dom_sweep_facts_only",
                source_entity_id="ent_facts_a",
                target_entity_id="ent_facts_b",
                relation_type="DEPENDS_ON",
                is_inferred=False,
                proposed_by="EXTRACTION",
                status="VERIFIED",
            )
        )
        await session.commit()

    summary = await app.state.graph_completion_service.sweep_stale_domains(
        limit=10
    )
    assert summary["queued"] == 1
