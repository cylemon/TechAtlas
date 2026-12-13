from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    CandidateOriginDomain,
    Entity,
    KnowledgeIntegration,
    ProposalJudgment,
    Relation,
    SeedDomain,
)
from app.db.session import create_engine, init_models
from app.normalization import normalize_name
from app.proposals.pipeline import ProposalPipeline
from app.proposals.types import (
    DomainProposalRequest,
    EntityProposal,
    KnowledgeProposalRequest,
    RelationProposal,
)
from app.services.background_jobs import BackgroundJobService
from app.services.proposal_judgments import ProposalJudgmentService
from app.workflows.domain_judgment import (
    DomainAdmission,
    DomainCharter,
    DomainJudgeService,
    DomainJudgmentOutput,
    DomainSourceNeed,
)
from app.workflows.knowledge_judgment import (
    KnowledgeEvidenceChoice,
    KnowledgeJudgeService,
    KnowledgeJudgmentOutput,
    KnowledgeNormalized,
)
from app.workflows.proposal_judgment import (
    ProposalJudgmentRunner,
)
from app.workflows.web_verification import WebVerificationService


class UnconfiguredSearch:
    async def availability(self) -> dict:
        return {
            "configured": False,
            "enabled": False,
            "connected": False,
        }

    async def search(self, **_kwargs) -> dict:
        raise AssertionError("unconfigured search must not run")


def _domain_output(
    *,
    decision: str = "DOMAIN",
    name: str = "Graph Retrieval",
) -> DomainJudgmentOutput:
    return DomainJudgmentOutput(
        admission=DomainAdmission(
            decision=decision,
            reasons=["测试理由"],
        ),
        charter=DomainCharter(
            name=name,
            aliases=["GraphRAG"],
            description=(
                "Graph Retrieval 研究用图结构组织与检索知识，"
                "服务于复杂问答与智能体推理。"
            ),
            scope_includes=[
                "知识图谱检索",
                "GraphRAG",
                "图索引",
            ],
            scope_excludes=["纯向量数据库", "通用数据库"],
            keywords=[
                "GraphRAG",
                "Knowledge Graph",
                "Retrieval",
                "RAG",
                "Graph Index",
                "Entity Linking",
                "Subgraph",
                "LLM",
            ],
            core_questions=[
                "图结构如何提升检索质量？",
                "GraphRAG 与向量检索如何结合？",
                "图检索的评测基准是什么？",
            ],
            name_basis="标准术语",
        ),
        source_need=DomainSourceNeed(
            preferred_adapters=["ARXIV"],
            query_hints=["GraphRAG survey"],
        ),
        rationale="测试判断",
    )


def _knowledge_output(
    *, trust: str = "INFERRED"
) -> KnowledgeJudgmentOutput:
    return KnowledgeJudgmentOutput(
        decision="ACCEPT",
        normalized=KnowledgeNormalized(
            name="Reranking",
            entity_type="TECHNIQUE",
            aliases=["重排序"],
            definition="对候选文档重新排序。",
        ),
        trust=trust,
        evidence=KnowledgeEvidenceChoice(kind="NONE"),
        reasons=[],
        warnings=[],
        novelty=0.7,
    )


@pytest.fixture
async def session_factory(tmp_path: Path):
    engine = create_engine(tmp_path / "pipeline.db")
    await init_models(engine)
    factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    yield factory
    await engine.dispose()


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "pipeline.db",
        proposal_judgment_timeout_sec=5.0,
        proposal_judgment_sync_wait_sec=1.0,
        proposal_judgment_ttl_days=30,
        proposal_web_timeout_sec=2.0,
    )


async def _seed_domain(factory) -> SeedDomain:
    async with factory() as session:
        domain = SeedDomain(
            id="dom_rag",
            name="RAG",
            normalized_name=normalize_name("RAG"),
            description="检索增强生成领域。",
            keywords_json=json.dumps(
                ["RAG", "Retrieval", "Generation"],
                ensure_ascii=False,
            ),
            is_active=True,
        )
        session.add(domain)
        await session.flush()
        session.add(
            Entity(
                id="ent_rag_root",
                domain_id=domain.id,
                name="RAG",
                normalized_name=normalize_name("RAG"),
                aliases_json="[]",
                entity_type="CONCEPT",
                is_root=True,
                is_orphan=False,
                status="VERIFIED",
            )
        )
        await session.commit()
        return domain


def _pipeline(
    tmp_path: Path,
    factory,
    *,
    domain_generator,
    knowledge_generator=None,
) -> ProposalPipeline:
    settings = _settings(tmp_path)
    judgments = ProposalJudgmentService(factory)
    web = WebVerificationService(
        UnconfiguredSearch(), settings
    )
    domain_judge = DomainJudgeService(
        factory,
        None,
        settings,
        generator=domain_generator,
    )
    knowledge_judge = KnowledgeJudgeService(
        factory,
        None,
        settings,
        generator=knowledge_generator,
    )
    return ProposalPipeline(
        factory,
        settings,
        judgment_service=judgments,
        web_verification=web,
        domain_judge=domain_judge,
        knowledge_judge=knowledge_judge,
    )


@pytest.mark.asyncio
async def test_domain_pipeline_creates_candidate_after_accept(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _domain_output()

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    receipt = await pipeline.submit_domain(
        DomainProposalRequest(
            name="Graph Retrieval",
            user_intent="持续跟踪 GraphRAG",
        )
    )
    assert receipt.status == "CREATED"
    assert receipt.candidate_id is not None
    assert receipt.judgment_status == "ACCEPTED"
    assert receipt.web_verification["status"] == (
        "SKIPPED_UNCONFIGURED"
    )

    async with session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, receipt.candidate_id
        )
        assert candidate is not None
        assert candidate.status == "PENDING_CONFIRMATION"
        assert candidate.judgment_id == receipt.judgment_id
        judgment = await session.get(
            ProposalJudgment, receipt.judgment_id
        )
        assert judgment is not None
        assert judgment.status == "ACCEPTED"
        assert judgment.pending_item_id == receipt.candidate_id


@pytest.mark.asyncio
async def test_invalid_domain_precheck_writes_judgment_only(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        raise AssertionError("invalid precheck must not call the model")

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    receipt = await pipeline.submit_domain(
        DomainProposalRequest(name="graph_retrieval")
    )
    assert receipt.status == "NEEDS_FIX"
    assert receipt.judgment_id is not None
    async with session_factory() as session:
        judgment = await session.get(
            ProposalJudgment, receipt.judgment_id
        )
        assert judgment is not None
        assert judgment.status == "NEEDS_FIX"
        candidates = int(
            await session.scalar(
                select(func.count()).select_from(
                    CandidateDomainPool
                )
            )
            or 0
        )
        assert candidates == 0


@pytest.mark.asyncio
async def test_domain_rejection_writes_judgment_without_candidate(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _domain_output(decision="INSUFFICIENT")

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    receipt = await pipeline.submit_domain(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert receipt.status == "REJECTED"
    assert receipt.candidate_id is None

    async with session_factory() as session:
        candidates = int(
            await session.scalar(
                select(func.count()).select_from(
                    CandidateDomainPool
                )
            )
            or 0
        )
        judgment = await session.get(
            ProposalJudgment, receipt.judgment_id
        )
        assert candidates == 0
        assert judgment is not None
        assert judgment.status == "REJECTED"
        assert judgment.expires_at is not None


@pytest.mark.asyncio
async def test_knowledge_pipeline_creates_candidate_and_integration_row(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)

    async def domain_generate(router, **kwargs):
        return _domain_output()

    async def knowledge_generate(router, **kwargs):
        return _knowledge_output()

    pipeline = _pipeline(
        tmp_path,
        session_factory,
        domain_generator=domain_generate,
        knowledge_generator=knowledge_generate,
    )
    receipt = await pipeline.submit_knowledge(
        KnowledgeProposalRequest(
            kind="ENTITY",
            domain_id=domain.id,
            entity=EntityProposal(
                name="Reranking",
                entity_type="TECHNIQUE",
                aliases=["重排序"],
            ),
            rationale="用户要求添加重排序。",
        )
    )
    assert receipt.status == "CREATED"
    assert receipt.trust == "INFERRED"
    assert len(receipt.item_ids) == 1
    entity_id = receipt.item_ids[0]

    async with session_factory() as session:
        entity = await session.get(Entity, entity_id)
        assert entity is not None
        assert entity.status == "PENDING_ADMISSION"
        assert entity.is_inferred is True
        assert entity.judgment_id == receipt.judgment_id
        integration = await session.get(
            KnowledgeIntegration, entity_id
        )
        assert integration is not None
        assert integration.status == "NOT_STARTED"
        judgment = await session.get(
            ProposalJudgment, receipt.judgment_id
        )
        assert judgment is not None
        assert judgment.status == "ACCEPTED"
        assert judgment.pending_item_id == entity_id


@pytest.mark.asyncio
async def test_knowledge_pipeline_creates_relation_candidate(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    async with session_factory() as session:
        session.add(
            Entity(
                id="ent_cross_encoder",
                domain_id=domain.id,
                name="Cross-Encoder",
                normalized_name=normalize_name("Cross-Encoder"),
                aliases_json="[]",
                entity_type="TECHNIQUE",
                status="VERIFIED",
            )
        )
        session.add(
            Entity(
                id="ent_vector_retrieval",
                domain_id=domain.id,
                name="Vector Retrieval",
                normalized_name=normalize_name(
                    "Vector Retrieval"
                ),
                aliases_json="[]",
                entity_type="CONCEPT",
                status="VERIFIED",
            )
        )
        await session.commit()

    async def generate(router, **kwargs):
        return KnowledgeJudgmentOutput(
            decision="ACCEPT",
            normalized=KnowledgeNormalized(
                name="Cross-Encoder",
                relation_type="USES",
                source_name="Cross-Encoder",
                target_name="Vector Retrieval",
            ),
            trust="INFERRED",
            evidence=KnowledgeEvidenceChoice(kind="NONE"),
        )

    pipeline = _pipeline(
        tmp_path,
        session_factory,
        domain_generator=generate,
        knowledge_generator=generate,
    )
    receipt = await pipeline.submit_knowledge(
        KnowledgeProposalRequest(
            kind="RELATION",
            domain_id=domain.id,
            relation=RelationProposal(
                source_name="Cross-Encoder",
                relation_type="USES",
                target_name="Vector Retrieval",
            ),
            rationale="重排序采用向量检索结果。",
        )
    )
    assert receipt.status == "CREATED"
    assert len(receipt.item_ids) == 1
    async with session_factory() as session:
        relation = await session.get(
            Relation, receipt.item_ids[0]
        )
        assert relation is not None
        assert relation.status == "PENDING_ADMISSION"
        assert relation.source_entity_id == "ent_cross_encoder"
        assert relation.target_entity_id == "ent_vector_retrieval"
        assert relation.is_inferred is True
        integration = await session.get(
            KnowledgeIntegration, relation.id
        )
        assert integration is not None
        assert integration.item_type == "RELATION"
        assert integration.status == "NOT_STARTED"


@pytest.mark.asyncio
async def test_knowledge_existing_entity_returns_existing(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    async with session_factory() as session:
        session.add(
            Entity(
                id="ent_existing",
                domain_id=domain.id,
                name="Reranking",
                normalized_name=normalize_name("Reranking"),
                aliases_json="[]",
                entity_type="TECHNIQUE",
                status="VERIFIED",
            )
        )
        await session.commit()

    async def generate(router, **kwargs):
        return _knowledge_output()

    pipeline = _pipeline(
        tmp_path,
        session_factory,
        domain_generator=generate,
        knowledge_generator=generate,
    )
    receipt = await pipeline.submit_knowledge(
        KnowledgeProposalRequest(
            kind="ENTITY",
            domain_id=domain.id,
            entity=EntityProposal(
                name="Reranking", entity_type="TECHNIQUE"
            ),
        )
    )
    assert receipt.status == "EXISTING"
    assert receipt.item_ids == []
    assert receipt.related["entity_id"] == "ent_existing"


@pytest.mark.asyncio
async def test_sync_timeout_leaves_judgment_and_job(
    tmp_path: Path, session_factory
):
    async def slow_generate(router, **kwargs):
        await asyncio.sleep(0.3)
        return _domain_output()

    pipeline = _pipeline(
        tmp_path,
        session_factory,
        domain_generator=slow_generate,
    )
    pipeline._judgment_wait_seconds = lambda _sync: 0.05
    receipt = await pipeline.submit_domain(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert receipt.status == "JUDGING"
    async with session_factory() as session:
        judgment = await session.get(
            ProposalJudgment, receipt.judgment_id
        )
        assert judgment is not None
        assert judgment.status == "JUDGING"
        job = (
            await session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.job_type
                    == "PROPOSAL_JUDGMENT"
                )
            )
        ).scalars().first()
        assert job is not None
        assert job.status == "PENDING"


@pytest.mark.asyncio
async def test_knowledge_sync_timeout_resumes_in_runner(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)

    async def slow_knowledge(router, **kwargs):
        await asyncio.sleep(0.3)
        return _knowledge_output()

    async def domain_generate(router, **kwargs):
        return _domain_output()

    pipeline = _pipeline(
        tmp_path,
        session_factory,
        domain_generator=domain_generate,
        knowledge_generator=slow_knowledge,
    )
    pipeline._judgment_wait_seconds = (
        lambda sync: 0.05 if sync else 5.0
    )
    receipt = await pipeline.submit_knowledge(
        KnowledgeProposalRequest(
            kind="ENTITY",
            domain_id=domain.id,
            entity=EntityProposal(
                name="Reranking",
                entity_type="TECHNIQUE",
            ),
        )
    )
    assert receipt.status == "JUDGING"
    async with session_factory() as session:
        job = (
            await session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.job_type
                    == "PROPOSAL_JUDGMENT"
                )
            )
        ).scalars().first()
        assert job is not None
        payload = json.loads(job.input_json)
        assert payload["kind"] == "ENTITY"

    runner = ProposalJudgmentRunner(
        pipeline, BackgroundJobService(session_factory)
    )
    summary = await runner.run_pending()
    assert summary["completed"] == 1
    async with session_factory() as session:
        judgment = await session.get(
            ProposalJudgment, receipt.judgment_id
        )
        assert judgment is not None
        assert judgment.status == "ACCEPTED"
        assert judgment.pending_item_id
        entity = await session.get(
            Entity, judgment.pending_item_id
        )
        assert entity is not None
        assert entity.status == "PENDING_ADMISSION"
        integration = await session.get(
            KnowledgeIntegration, entity.id
        )
        assert integration is not None
        assert integration.status == "NOT_STARTED"


@pytest.mark.asyncio
async def test_rejudge_does_not_create_second_candidate(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _domain_output()

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    first = await pipeline.submit_domain(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert first.candidate_id is not None

    second = await pipeline.rejudge_candidate(
        first.candidate_id
    )
    assert second.candidate_id == first.candidate_id
    assert second.status == "CREATED"

    async with session_factory() as session:
        candidates = int(
            await session.scalar(
                select(func.count()).select_from(
                    CandidateDomainPool
                )
            )
            or 0
        )
        judgments = int(
            await session.scalar(
                select(func.count()).select_from(
                    ProposalJudgment
                )
            )
            or 0
        )
        assert candidates == 1
        assert judgments == 2


@pytest.mark.asyncio
async def test_scout_candidate_is_rejudged_into_full_charter(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _domain_output(name="Neuromorphic Chip")

    async with session_factory() as session:
        session.add(
            CandidateDomainPool(
                id="cand_scout",
                candidate_name="Neuromorphic Chip",
                normalized_key=normalize_name(
                    "Neuromorphic Chip"
                ),
                origins_json='["SCOUT"]',
                status="PENDING_CONFIRMATION",
                cross_domain_scenario="神经形态芯片 × 智能体。",
                scout_rationale="跨域硬件赋能。",
                origin_context_json=json.dumps(
                    {
                        "scout_evidence": [
                            {
                                "source_id": "src_scout",
                                "quote": "Neuromorphic chips use "
                                "event-driven circuits.",
                            }
                        ]
                    }
                ),
            )
        )
        await session.commit()

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    receipt = await pipeline.rejudge_candidate("cand_scout")
    assert receipt.status == "CREATED"
    assert receipt.judgment_status == "ACCEPTED"
    async with session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, "cand_scout"
        )
        assert candidate is not None
        assert candidate.description
        assert candidate.judgment_id is not None
        source_need = json.loads(candidate.source_need_json)
        assert source_need["query_hints"]
        validation = json.loads(candidate.validation_json)
        assert validation["ready"] is True
        assert validation.get("rejudging") is not True


@pytest.mark.asyncio
async def test_proposal_judgment_runner_rejudges_candidate(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _domain_output()

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    created = await pipeline.submit_domain(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert created.candidate_id is not None
    async with session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, created.candidate_id
        )
        assert candidate is not None
        candidate.validation_json = json.dumps(
            {
                "ready": True,
                "hard_errors": [],
                "user_edited_fields": ["description"],
            }
        )
        await session.commit()

    job = await pipeline._judgments.enqueue_rejudge(
        created.candidate_id
    )
    assert job["job_id"]
    runner = ProposalJudgmentRunner(
        pipeline, BackgroundJobService(session_factory)
    )
    summary = await runner.run_pending()
    assert summary["completed"] == 1

    async with session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, created.candidate_id
        )
        assert candidate is not None
        assert candidate.judgment_id is not None
        validation = json.loads(candidate.validation_json)
        assert validation.get("rejudging") is not True
        assert validation.get("user_edited_fields") == [
            "description"
        ]
        judgments = int(
            await session.scalar(
                select(func.count()).select_from(
                    ProposalJudgment
                )
            )
            or 0
        )
        assert judgments == 2


@pytest.mark.asyncio
async def test_scout_job_creates_candidate_after_judgment(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)

    async def generate(router, **kwargs):
        return _domain_output(name="Graph Retrieval")

    pipeline = _pipeline(
        tmp_path, session_factory, domain_generator=generate
    )
    judgments = ProposalJudgmentService(session_factory)
    job = await judgments.enqueue_scout_proposal(
        {
            "name": "Graph Retrieval",
            "origin": "SCOUT",
            "user_intent": "图检索 × RAG。",
            "rationale": "原文明确陈述图检索用于 RAG。",
            "origin_domain_id": domain.id,
            "supporting_source_ids": ["src_scout"],
            "cross_domain_scenario": "图检索 × RAG。",
            "recommendation_level": "HIGH",
            "scout_confidence": 0.8,
            "scout_rationale": "原文明确陈述。",
            "scout_evidence": [
                {
                    "source_id": "src_scout",
                    "quote": "Graph retrieval improves RAG.",
                }
            ],
            "similar_hints": [
                {
                    "kind": "CANDIDATE",
                    "id": "cand_hint",
                    "name": "GraphRAG",
                    "similarity": 0.93,
                    "matched_by": "SEMANTIC",
                }
            ],
        }
    )
    runner = ProposalJudgmentRunner(
        pipeline, BackgroundJobService(session_factory)
    )
    status = await runner.run_job(job["job_id"])
    assert status == "COMPLETED"

    async with session_factory() as session:
        candidate = (
            await session.execute(
                select(CandidateDomainPool).where(
                    CandidateDomainPool.candidate_name
                    == "Graph Retrieval"
                )
            )
        ).scalars().first()
        assert candidate is not None
        assert candidate.status == "PENDING_CONFIRMATION"
        assert candidate.origins_json == '["SCOUT"]'
        assert json.loads(
            candidate.supporting_source_ids_json
        ) == ["src_scout"]
        context = json.loads(candidate.origin_context_json)
        assert context["duplicate_hints"][0]["id"] == "cand_hint"
        origin = await session.get(
            CandidateOriginDomain,
            (candidate.id, domain.id),
        )
        assert origin is not None
        judgment = await session.scalar(
            select(ProposalJudgment).where(
                ProposalJudgment.proposal_kind == "DOMAIN",
                ProposalJudgment.origin == "SCOUT",
            )
        )
        assert judgment is not None
        assert judgment.status == "ACCEPTED"
        assert judgment.pending_item_id == candidate.id
        job_row = await session.get(
            BackgroundJob, job["job_id"]
        )
        assert job_row is not None
        assert job_row.status == "COMPLETED"
