from __future__ import annotations

import json

import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    CandidateOriginDomain,
    DataSource,
    ProposalJudgment,
    SeedDomain,
    Source,
    SourceDomainProcessing,
    SystemConfig,
)
from app.proposals.pipeline import ProposalPipeline
from app.services.background_jobs import BackgroundJobService
from app.services.domain_colors import DOMAIN_COLOR_PALETTE
from app.services.proposal_judgments import ProposalJudgmentService
from app.workflows.domain_judgment import DomainJudgeService
from app.workflows.extraction import ExtractionService
from app.workflows.knowledge_judgment import KnowledgeJudgeService
from app.workflows.proposal_judgment import ProposalJudgmentRunner
from app.workflows.scout import ScoutService
from app.workflows.web_verification import WebVerificationService
from tests.helpers import create_domain_direct
from tests.test_extraction import (
    FakeExtractionRouter,
    _extraction,
    _relevance,
)
from tests.test_proposal_pipeline import (
    UnconfiguredSearch,
    _domain_output,
)

DOMAIN_ID = "dom_evolution"
CHANNEL_ID = "ds_evolution"
SOURCE_ID = "src_evolution"
EXCERPT = (
    "GRPO is a reinforcement learning algorithm. "
    "GraphRAG combines knowledge graphs with retrieval for agent "
    "reasoning."
)
SCOUT_QUOTE = (
    "GraphRAG combines knowledge graphs with retrieval for agent "
    "reasoning."
)


def _scout_candidate(
    name: str = "Knowledge Graph",
    *,
    quote: str = SCOUT_QUOTE,
    scenario: str = "知识图谱 × AI Agent：用图结构增强智能体推理。",
    level: str = "HIGH",
    confidence: float = 0.82,
) -> dict:
    return {
        "name": name,
        "normalized_key": name.lower().replace(" ", ""),
        "cross_domain_scenario": scenario,
        "evidence_quote": quote,
        "recommendation_level": level,
        "confidence": confidence,
        "rationale": (
            "原文明确把知识图谱与检索组合用于智能体推理，"
            "属于跨域赋能而非普通共现。"
        ),
    }


def _scout(candidates: list[dict]) -> dict:
    return {"candidates": candidates}


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


async def _seed_extraction(app) -> None:
    async with app.state.session_factory() as session:
        if await session.get(SeedDomain, DOMAIN_ID) is None:
            session.add(
                SeedDomain(
                    id=DOMAIN_ID,
                    name="AI Agent",
                    description="关注智能体推理与图检索增强。",
                    keywords_json='["agent", "reasoning"]',
                    core_questions_json='["图结构如何增强推理？"]',
                    is_active=True,
                )
            )
        if await session.get(DataSource, CHANNEL_ID) is None:
            session.add(
                DataSource(
                    id=CHANNEL_ID,
                    name="Evolution Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://example.com/evolution.xml",
                    adapter_config_json="{}",
                    fetch_interval_sec=21600,
                    status="ACTIVE",
                )
            )
        await session.flush()
        session.add(
            Source(
                id=SOURCE_ID,
                channel_id=CHANNEL_ID,
                source_kind="RSS_ATOM",
                title="GraphRAG for agents",
                url="https://example.com/graphrag",
                raw_content_hash="hash-evolution",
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


def _service(app, router, *, runs: int = 1) -> ExtractionService:
    settings = app.state.settings.model_copy(
        update={
            "extraction_sampling_runs": runs,
            "extraction_batch_size": 10,
        }
    )
    return ExtractionService(
        app.state.session_factory,
        router,
        settings,
    )


async def _candidate_rows(app) -> list[CandidateDomainPool]:
    async with app.state.session_factory() as session:
        return list(
            (
                await session.execute(
                    select(CandidateDomainPool).order_by(
                        CandidateDomainPool.id
                    )
                )
            )
            .scalars()
            .all()
        )


async def test_scout_enqueues_judgment_without_writing_candidate_pool(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    router = FakeExtractionRouter(
        [],
        scout_responses=[_scout([_scout_candidate()])],
    )
    enqueued: list[dict] = []

    async def enqueue(payload: dict) -> dict:
        enqueued.append(payload)
        return {"job_id": f"job_{len(enqueued)}"}

    scout = ScoutService(
        app.state.session_factory,
        router,
        app.state.settings,
        judgment_enqueuer=enqueue,
    )
    result = await scout.run(
        evidence_source_id=SOURCE_ID,
        domain_id=DOMAIN_ID,
        domain_name="AI Agent",
        domain_description=None,
        domain_keywords=[],
        raw_excerpt=EXCERPT,
        source_title="GraphRAG",
    )
    assert result["candidates"] == 1
    assert result["enqueued"] == 1
    assert await _candidate_rows(app) == []
    async with app.state.session_factory() as session:
        origin_count = int(
            await session.scalar(
                select(func.count()).select_from(
                    CandidateOriginDomain
                )
            )
            or 0
        )
    assert origin_count == 0

    payload = enqueued[0]
    assert payload["name"] == "Knowledge Graph"
    assert payload["origin"] == "SCOUT"
    assert payload["origin_domain_id"] == DOMAIN_ID
    assert payload["supporting_source_ids"] == [SOURCE_ID]
    assert payload["recommendation_level"] == "HIGH"
    assert payload["scout_confidence"] == 0.82
    assert payload["cross_domain_scenario"].startswith("知识图谱")
    assert payload["scout_evidence"] == [
        {"source_id": SOURCE_ID, "quote": SCOUT_QUOTE}
    ]


class FakeSemanticRouter(FakeExtractionRouter):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.embed_calls: list[dict] = []

    async def embed_texts(
        self,
        *,
        provider_id,
        model_id,
        texts,
        timeout_sec=None,
    ):
        self.embed_calls.append(
            {
                "provider_id": provider_id,
                "model_id": model_id,
                "texts": list(texts),
                "timeout_sec": timeout_sec,
            }
        )
        vectors = []
        for text in texts:
            lowered = text.lower()
            if "knowledge" in lowered or "graph" in lowered:
                vectors.append([1.0, 0.0])
            else:
                vectors.append([0.0, 1.0])
        return vectors


async def _enable_fake_embedding(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SystemConfig(
                config_key="embedding.model",
                config_value=json.dumps(
                    {
                        "provider_id": "fake",
                        "model_id": "fake-embed",
                    }
                ),
                value_type="JSON",
                category="VECTOR_SEARCH",
                description="test embedding selection",
            )
        )
        await session.commit()


async def test_scout_semantic_similarity_is_hint_only(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    await _enable_fake_embedding(app)
    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id="cand_hint_target",
                candidate_name="Knowledge Graph",
                normalized_key="knowledgegraph",
                cross_domain_scenario="已有候选。",
            )
        )
        await session.commit()
    router = FakeSemanticRouter(
        [],
        scout_responses=[
            _scout([_scout_candidate(name="Graph Knowledge")])
        ],
    )
    enqueued: list[dict] = []

    async def enqueue(payload: dict) -> dict:
        enqueued.append(payload)
        return {"job_id": f"job_{len(enqueued)}"}

    scout = ScoutService(
        app.state.session_factory,
        router,
        app.state.settings,
        judgment_enqueuer=enqueue,
    )
    result = await scout.run(
        evidence_source_id="src_semantic_1",
        domain_id=DOMAIN_ID,
        domain_name="AI Agent",
        domain_description=None,
        domain_keywords=[],
        raw_excerpt=EXCERPT,
        source_title="GraphRAG",
    )
    assert result["enqueued"] == 1
    candidates = await _candidate_rows(app)
    # Scout only produced a hint; it did not create the second candidate.
    assert [candidate.id for candidate in candidates] == [
        "cand_hint_target"
    ]
    assert "embedding_model" not in enqueued[0]
    hints = enqueued[0]["similar_hints"]
    assert hints and hints[0]["id"] == "cand_hint_target"
    assert hints[0]["similarity"] == 1.0
    embedded_texts = [
        text
        for call in router.embed_calls
        for text in call["texts"]
    ]
    assert "Knowledge Graph" in embedded_texts
    assert "Graph Knowledge" in embedded_texts


async def test_scout_rejects_existing_and_ungrounded_candidates(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    router = FakeExtractionRouter(
        [_relevance(), _extraction(include_relation=False)],
        scout_responses=[
            _scout(
                [
                    _scout_candidate(name="AI Agent"),
                    _scout_candidate(
                        name="Quantum Ledger",
                        quote="Quantum ledgers replace graph retrieval.",
                    ),
                ]
            )
        ],
    )
    summary = await _service(app, router).run_pending()
    assert summary["done"] == 1
    assert await _candidate_rows(app) == []


async def test_scout_respects_governance_cap(running_app) -> None:
    app = running_app
    await _seed_extraction(app)
    async with app.state.session_factory() as session:
        config = await session.get(
            SystemConfig, "scout.max_candidates_per_item"
        )
        assert config is not None
        config.config_value = "1"
        await session.commit()

    router = FakeExtractionRouter(
        [],
        scout_responses=[
            _scout(
                [
                    _scout_candidate(name="Knowledge Graph"),
                    _scout_candidate(
                        name="Retrieval Augmentation",
                        quote=SCOUT_QUOTE,
                    ),
                ]
            )
        ],
    )
    enqueued: list[dict] = []

    async def enqueue(payload: dict) -> dict:
        enqueued.append(payload)
        return {"job_id": f"job_{len(enqueued)}"}

    scout = ScoutService(
        app.state.session_factory,
        router,
        app.state.settings,
        judgment_enqueuer=enqueue,
    )
    result = await scout.run(
        evidence_source_id=SOURCE_ID,
        domain_id=DOMAIN_ID,
        domain_name="AI Agent",
        domain_description=None,
        domain_keywords=[],
        raw_excerpt=EXCERPT,
        source_title="GraphRAG",
    )
    assert result["candidates"] == 1
    assert await _candidate_rows(app) == []
    assert [payload["name"] for payload in enqueued] == [
        "Knowledge Graph"
    ]


async def test_candidate_overview_filters_and_promotion(
    client, app
) -> None:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Evolution Feed",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": "https://example.com/evolution.xml",
            "adapter_config": {},
        },
    )
    assert response.status_code == 200, response.text
    channel = response.json()["data"]

    domain = await create_domain_direct(app, name="AI Agent")
    domain_id = domain["id"]

    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_candidate_evidence",
                channel_id=channel["id"],
                source_kind="RSS_ATOM",
                title="GraphRAG for agents",
                url="https://example.com/graphrag",
                raw_content_hash="hash-candidate-evidence",
                raw_excerpt=EXCERPT,
            )
        )
        session.add(
            Source(
                id="src_candidate_dialogue",
                source_kind="USER_DIALOGUE",
                title="User note",
                raw_content_hash="hash-candidate-dialogue",
                raw_excerpt="Knowledge Graph is useful.",
            )
        )
        session.add(
            ProposalJudgment(
                id="pj_cand_api",
                proposal_kind="DOMAIN",
                origin="CONVERSATION",
                trust_mode="DECLARED",
                normalized_key="knowledgegraph",
                proposed_name="Knowledge Graph",
                status="ACCEPTED",
                verdict="DOMAIN",
                pending_item_id="cand_api",
            )
        )
        session.add(
            CandidateDomainPool(
                id="cand_api",
                candidate_name="Knowledge Graph",
                normalized_key="knowledgegraph",
                cross_domain_scenario="知识图谱 × AI Agent。",
                recommendation_level="HIGH",
                scout_confidence=0.8,
                scout_rationale="跨域赋能。",
                supporting_source_count=3,
                supporting_source_ids_json=json.dumps(
                    [
                        "src_candidate_evidence",
                        "src_candidate_dialogue",
                        "src_missing",
                    ]
                ),
                status="PENDING_CONFIRMATION",
                judgment_id="pj_cand_api",
                description="知识图谱定义。",
                keywords_json=json.dumps(
                    ["graph", "retrieval"], ensure_ascii=False
                ),
                admission_json=json.dumps(
                    {"decision": "DOMAIN", "reasons": ["测试准入。"]},
                    ensure_ascii=False,
                ),
                validation_json=json.dumps({"ready": True}),
                source_plan_status="READY",
                source_plan_json=json.dumps(
                    {
                        "items": [
                            {
                                "mode": "EXISTING",
                                "existing_source_id": channel["id"],
                                "suggestion_id": "sug_existing",
                                "name": "Evolution Feed",
                                "adapter_type": "RSS_ATOM",
                                "endpoint_or_query": (
                                    "https://example.com/evolution.xml"
                                ),
                                "adapter_config": {},
                                "fetch_interval_sec": 21600,
                                "origin": "USER",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
            )
        )
        session.add(
            CandidateOriginDomain(
                candidate_id="cand_api",
                domain_id=domain_id,
                scenario="知识图谱 × AI Agent。",
            )
        )
        session.add(
            CandidateDomainPool(
                id="cand_second",
                candidate_name="Neuromorphic Chip",
                normalized_key="neuromorphicchip",
                cross_domain_scenario="神经形态芯片 × 智能体。",
                recommendation_level="MEDIUM",
                scout_rationale="潜在硬件赋能。",
            )
        )
        await session.commit()

    response = await client.get("/api/v1/evolution/overview")
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["counts"] == {
        "PENDING_CONFIRMATION": 2,
        "PROMOTED": 0,
        "DELETED": 0,
    }
    candidate = next(
        item
        for item in payload["items"]
        if item["id"] == "cand_api"
    )
    assert candidate["origin_domains"][0]["domain_name"] == "AI Agent"
    assert candidate["supporting_source_count"] == 3
    assert len(candidate["supporting_sources"]) == 1
    assert (
        candidate["supporting_sources"][0]["evidence_source_id"]
        == "src_candidate_evidence"
    )
    assert (
        candidate["supporting_sources"][0]["channel_id"]
        == channel["id"]
    )
    assert (
        candidate["supporting_sources"][0]["channel_name"]
        == "Evolution Feed"
    )

    response = await client.post(
        "/api/v1/evolution/candidates/cand_api/promote",
        json={"create_active": True},
    )
    assert response.status_code == 200, response.text
    promoted = response.json()["data"]
    assert promoted["status"] == "PROMOTED"
    assert promoted["promoted_domain_id"].startswith("dom_")

    response = await client.get(
        f"/api/v1/domains/{promoted['promoted_domain_id']}"
    )
    assert response.status_code == 200
    created_domain = response.json()["data"]
    assert created_domain["name"] == "Knowledge Graph"
    assert created_domain["channel_count"] == 1
    assert created_domain["description"] == "知识图谱定义。"
    assert created_domain["keywords"] == ["graph", "retrieval"]
    assert created_domain["profile_job"] is None
    assert created_domain["accent_color"] in DOMAIN_COLOR_PALETTE

    response = await client.get("/api/v1/evolution/overview")
    remaining_ids = [
        item["id"] for item in response.json()["data"]["items"]
    ]
    assert remaining_ids == ["cand_second"]

    response = await client.delete(
        "/api/v1/evolution/candidates/cand_second"
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "deleted": True,
        "candidate_id": "cand_second",
    }

    response = await client.get("/api/v1/evolution/overview")
    assert [
        item["id"] for item in response.json()["data"]["items"]
    ] == []
    assert response.json()["data"]["counts"] == {
        "PENDING_CONFIRMATION": 0,
        "PROMOTED": 1,
        "DELETED": 0,
    }

    invalid_status = await client.get(
        "/api/v1/evolution/overview?status=DISMISSED"
    )
    assert invalid_status.status_code == 422

    response = await client.delete(
        "/api/v1/evolution/candidates/cand_missing"
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40406


async def test_deleting_promoted_domain_removes_candidate(
    client, app
) -> None:
    domain = await create_domain_direct(
        app, name="Promoted Domain"
    )
    domain_id = domain["id"]

    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id="cand_promoted_cascade",
                candidate_name="Promoted Domain",
                normalized_key="promoteddomain",
                promoted_domain_id=domain_id,
            )
        )
        await session.commit()

    response = await client.delete(f"/api/v1/domains/{domain_id}")
    assert response.status_code == 200, response.text

    async with app.state.session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, "cand_promoted_cascade"
        )
    assert candidate is None


async def test_ignored_candidate_can_reappear(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id="cand_ignored",
                candidate_name="Knowledge Graph",
                normalized_key="knowledgegraph",
                cross_domain_scenario="旧场景。",
                recommendation_level="EXPLORATORY",
                supporting_source_count=1,
                supporting_source_ids_json=json.dumps(["src_old"]),
            )
        )
        await session.commit()

    result = await app.state.candidate_service.delete_candidate(
        "cand_ignored"
    )
    assert result["deleted"] is True
    assert await _candidate_rows(app) == []

    router = FakeExtractionRouter(
        [],
        scout_responses=[_scout([_scout_candidate()])],
    )
    enqueued: list[dict] = []

    async def enqueue(payload: dict) -> dict:
        enqueued.append(payload)
        return {"job_id": f"job_{len(enqueued)}"}

    scout = ScoutService(
        app.state.session_factory,
        router,
        app.state.settings,
        judgment_enqueuer=enqueue,
    )
    result = await scout.run(
        evidence_source_id=SOURCE_ID,
        domain_id=DOMAIN_ID,
        domain_name="AI Agent",
        domain_description=None,
        domain_keywords=[],
        raw_excerpt=EXCERPT,
        source_title="GraphRAG",
    )
    assert result["enqueued"] == 1
    assert [payload["name"] for payload in enqueued] == [
        "Knowledge Graph"
    ]
    assert await _candidate_rows(app) == []


async def test_scout_rejects_speculative_judgment(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    speculative = _scout_candidate()
    speculative["rationale"] = "该方向可能成为值得关注的独立领域。"
    router = FakeExtractionRouter(
        [],
        scout_responses=[_scout([speculative])],
    )
    enqueued: list[dict] = []

    async def enqueue(payload: dict) -> dict:
        enqueued.append(payload)
        return {"job_id": "job_1"}

    scout = ScoutService(
        app.state.session_factory,
        router,
        app.state.settings,
        judgment_enqueuer=enqueue,
    )
    result = await scout.run(
        evidence_source_id=SOURCE_ID,
        domain_id=DOMAIN_ID,
        domain_name="AI Agent",
        domain_description=None,
        domain_keywords=[],
        raw_excerpt=EXCERPT,
        source_title="GraphRAG",
    )
    assert result["candidates"] == 0
    assert enqueued == []
    assert await _candidate_rows(app) == []


async def test_scout_candidate_is_created_only_after_judgment(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    router = FakeExtractionRouter(
        [_relevance(), _extraction(include_relation=False)],
        scout_responses=[_scout([_scout_candidate()])],
    )
    settings = app.state.settings
    judgments = ProposalJudgmentService(
        app.state.session_factory
    )

    async def generate(_router, **_kwargs):
        return _domain_output(name="Knowledge Graph")

    pipeline = ProposalPipeline(
        app.state.session_factory,
        settings,
        judgment_service=judgments,
        web_verification=WebVerificationService(
            UnconfiguredSearch(), settings
        ),
        domain_judge=DomainJudgeService(
            app.state.session_factory,
            router,
            settings,
            generator=generate,
        ),
        knowledge_judge=KnowledgeJudgeService(
            app.state.session_factory,
            router,
            settings,
        ),
    )
    runner = ProposalJudgmentRunner(
        pipeline,
        BackgroundJobService(app.state.session_factory),
    )
    scout = ScoutService(
        app.state.session_factory,
        router,
        settings,
        judgment_enqueuer=judgments.enqueue_scout_proposal,
    )
    extraction = ExtractionService(
        app.state.session_factory,
        router,
        settings,
        scout_service=scout,
    )
    result = await extraction.process_row(SOURCE_ID, DOMAIN_ID)
    assert result["status"] == "DONE"
    assert await _candidate_rows(app) == []

    async with app.state.session_factory() as session:
        jobs = list(
            (
                await session.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.job_type
                        == "PROPOSAL_JUDGMENT",
                        BackgroundJob.status == "PENDING",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(jobs) == 1
    job_payload = json.loads(jobs[0].input_json)
    assert job_payload["kind"] == "SCOUT"
    assert (
        job_payload["payload"]["origin_domain_id"] == DOMAIN_ID
    )

    summary = await runner.run_pending()
    assert summary["completed"] == 1

    candidates = await _candidate_rows(app)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.candidate_name == "Knowledge Graph"
    assert candidate.status == "PENDING_CONFIRMATION"
    assert candidate.origins_json == '["SCOUT"]'
    assert json.loads(candidate.supporting_source_ids_json) == [
        SOURCE_ID
    ]
    async with app.state.session_factory() as session:
        judgment = await session.get(
            ProposalJudgment, candidate.judgment_id
        )
        assert judgment is not None
        assert judgment.origin == "SCOUT"
        assert judgment.status == "ACCEPTED"
        assert judgment.pending_item_id == candidate.id
        origin = await session.get(
            CandidateOriginDomain,
            (candidate.id, DOMAIN_ID),
        )
        assert origin is not None


async def test_scout_judgment_job_is_deduplicated(
    running_app,
) -> None:
    app = running_app
    await _seed_extraction(app)
    service = ProposalJudgmentService(
        app.state.session_factory
    )
    payload = {
        "name": "Knowledge Graph",
        "origin": "SCOUT",
        "origin_domain_id": DOMAIN_ID,
        "supporting_source_ids": [SOURCE_ID],
        "cross_domain_scenario": "知识图谱 × AI Agent。",
        "scout_evidence": [
            {"source_id": SOURCE_ID, "quote": SCOUT_QUOTE}
        ],
    }
    first = await service.enqueue_scout_proposal(payload)
    second = await service.enqueue_scout_proposal(payload)
    assert first["job_id"]
    assert second["job_id"] == first["job_id"]
    assert second["deduped"] is True
    async with app.state.session_factory() as session:
        job_count = int(
            await session.scalar(
                select(func.count())
                .select_from(BackgroundJob)
                .where(
                    BackgroundJob.job_type
                    == "PROPOSAL_JUDGMENT"
                )
            )
            or 0
        )
    assert job_count == 1


async def test_legacy_candidate_routes_are_removed(client) -> None:
    promote = await client.post(
        "/api/v1/evolution/promote",
        json={"candidate_id": "cand_missing", "name": "Legacy"},
    )
    assert promote.status_code in {404, 405}
    dismiss = await client.post(
        "/api/v1/evolution/dismiss",
        json={"candidate_id": "cand_missing"},
    )
    assert dismiss.status_code in {404, 405}
