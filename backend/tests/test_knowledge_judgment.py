from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import Entity, SeedDomain
from app.db.session import create_engine, init_models
from app.normalization import normalize_name
from app.proposals.normalization import (
    EntityPrecheck,
    precheck_relation,
)
from app.proposals.types import (
    EntityProposal,
    KnowledgeProposalRequest,
    RelationProposal,
    UserEvidence,
)
from app.workflows.knowledge_judgment import (
    KnowledgeEvidenceChoice,
    KnowledgeJudgeService,
    KnowledgeJudgmentOutput,
    KnowledgeNormalized,
)


@pytest.fixture
async def session_factory(tmp_path: Path):
    engine = create_engine(tmp_path / "knowledge-judge.db")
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
        db_path=tmp_path / "knowledge-judge.db",
        proposal_judgment_timeout_sec=5.0,
    )


async def _seed_domain(factory, name: str = "RAG") -> SeedDomain:
    async with factory() as session:
        domain = SeedDomain(
            id="dom_rag",
            name=name,
            normalized_name=normalize_name(name),
            description="RAG 领域",
            keywords_json=json.dumps(["RAG", "Retrieval"]),
            is_active=True,
        )
        session.add(domain)
        await session.commit()
        return domain


async def _seed_entity(
    factory,
    *,
    domain_id: str,
    name: str,
    entity_type: str,
) -> Entity:
    async with factory() as session:
        entity = Entity(
            id=f"ent_{normalize_name(name)}",
            domain_id=domain_id,
            name=name,
            normalized_name=normalize_name(name),
            aliases_json="[]",
            entity_type=entity_type,
            status="VERIFIED",
        )
        session.add(entity)
        await session.commit()
        return entity


def _entity_output(
    *,
    name: str = "Cross-Encoder Reranking",
    trust: str = "FACT",
    evidence_kind: str = "USER",
    quote: str | None = "Cross-Encoder Reranking improves retrieval.",
) -> KnowledgeJudgmentOutput:
    return KnowledgeJudgmentOutput(
        decision="ACCEPT",
        normalized=KnowledgeNormalized(
            name=name,
            entity_type="TECHNIQUE",
            aliases=["重排序"],
            definition="用交叉编码器对候选文档重排序。",
        ),
        trust=trust,
        evidence=KnowledgeEvidenceChoice(
            kind=evidence_kind,
            quote=quote,
        ),
        reasons=[],
        warnings=[],
        novelty=0.8,
    )


@pytest.mark.asyncio
async def test_entity_fact_candidate_when_user_quote_anchors(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    source_text = (
        "Reranking techniques are widely used. "
        "Cross-Encoder Reranking improves retrieval."
    )

    async def generate(router, **kwargs):
        return _entity_output()

    service = KnowledgeJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    request = KnowledgeProposalRequest(
        kind="ENTITY",
        domain_id=domain.id,
        entity=EntityProposal(
            name="Cross-Encoder Reranking",
            entity_type="TECHNIQUE",
            aliases=["重排序"],
        ),
        user_evidence=UserEvidence(
            quote="Cross-Encoder Reranking improves retrieval.",
            source_text=source_text,
        ),
        rationale="用户要求添加重排序。",
    )
    result = await service.judge_declared(
        request,
        domain=domain,
        entity_precheck=EntityPrecheck(status="OK"),
    )
    assert result.accepted is True
    assert result.trust == "FACT"
    assert result.evidence is not None
    assert result.entity["name"] == "Cross-Encoder Reranking"


@pytest.mark.asyncio
async def test_fact_downgrades_when_quote_does_not_anchor(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)

    async def generate(router, **kwargs):
        return _entity_output()

    service = KnowledgeJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    request = KnowledgeProposalRequest(
        kind="ENTITY",
        domain_id=domain.id,
        entity=EntityProposal(
            name="Cross-Encoder Reranking",
            entity_type="TECHNIQUE",
        ),
        user_evidence=UserEvidence(
            quote="Cross-Encoder Reranking improves retrieval.",
            source_text="This page is about something else.",
        ),
    )
    result = await service.judge_declared(
        request,
        domain=domain,
        entity_precheck=EntityPrecheck(status="OK"),
    )
    assert result.accepted is True
    assert result.trust == "INFERRED"
    assert result.evidence is None
    assert any(
        "降级" in item for item in result.warnings
    )


@pytest.mark.asyncio
async def test_existing_entity_is_not_duplicated(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    existing = await _seed_entity(
        session_factory,
        domain_id=domain.id,
        name="Cross-Encoder Reranking",
        entity_type="TECHNIQUE",
    )

    async def generate(router, **kwargs):
        return _entity_output(trust="INFERRED", evidence_kind="NONE", quote=None)

    service = KnowledgeJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    request = KnowledgeProposalRequest(
        kind="ENTITY",
        domain_id=domain.id,
        entity=EntityProposal(
            name="Cross-Encoder Reranking",
            entity_type="TECHNIQUE",
        ),
    )
    result = await service.judge_declared(
        request, domain=domain
    )
    assert result.decision == "EXISTING"
    assert result.related_entity_id == existing.id
    assert result.accepted is False


@pytest.mark.asyncio
async def test_relation_ontology_validation(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    await _seed_entity(
        session_factory,
        domain_id=domain.id,
        name="RAG",
        entity_type="CONCEPT",
    )
    await _seed_entity(
        session_factory,
        domain_id=domain.id,
        name="Cross-Encoder",
        entity_type="TECHNIQUE",
    )

    async def generate(router, **kwargs):
        return KnowledgeJudgmentOutput(
            decision="ACCEPT",
            normalized=KnowledgeNormalized(
                name="RAG",
                relation_type="EVALUATED_ON",
                source_name="RAG",
                target_name="Cross-Encoder",
            ),
            trust="INFERRED",
            evidence=KnowledgeEvidenceChoice(kind="NONE"),
        )

    service = KnowledgeJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    request = KnowledgeProposalRequest(
        kind="RELATION",
        domain_id=domain.id,
        relation=RelationProposal(
            source_name="RAG",
            relation_type="EVALUATED_ON",
            target_name="Cross-Encoder",
        ),
    )
    async with session_factory() as session:
        precheck = await precheck_relation(
            session,
            domain_id=domain.id,
            relation=request.relation,
        )
    result = await service.judge_declared(
        request, domain=domain, relation_precheck=precheck
    )
    assert result.decision == "NEEDS_FIX"
    assert any(
        "不匹配" in item
        for item in result.validation["hard_errors"]
    )


@pytest.mark.asyncio
async def test_evidence_gated_accepts_anchored_quote(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    service = KnowledgeJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=None,
    )
    request = KnowledgeProposalRequest(
        kind="ENTITY",
        origin="EXTRACTION",
        domain_id=domain.id,
        entity=EntityProposal(
            name="Reranking",
            entity_type="TECHNIQUE",
        ),
        evidence_quote="Reranking improves retrieval.",
    )
    result = await service.evaluate_evidence_gated(
        request,
        domain=domain,
        evidence_quote="Reranking improves retrieval quality",
        source_excerpt=(
            "Reranking improves retrieval quality for RAG."
        ),
        entity_precheck=EntityPrecheck(status="OK"),
        source_id="src_1",
    )
    assert result.accepted is True
    assert result.trust == "FACT"
    assert result.evidence["source_id"] == "src_1"


@pytest.mark.asyncio
async def test_evidence_gated_rejects_unanchored_quote(
    tmp_path: Path, session_factory
):
    domain = await _seed_domain(session_factory)
    service = KnowledgeJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=None,
    )
    request = KnowledgeProposalRequest(
        kind="ENTITY",
        origin="EXTRACTION",
        domain_id=domain.id,
        entity=EntityProposal(
            name="Reranking",
            entity_type="TECHNIQUE",
        ),
    )
    result = await service.evaluate_evidence_gated(
        request,
        domain=domain,
        evidence_quote="Reranking improves retrieval.",
        source_excerpt="The page talks about databases.",
        entity_precheck=EntityPrecheck(status="OK"),
    )
    assert result.accepted is False
    assert result.decision == "NEEDS_FIX"
    assert any(
        "锚定" in item
        for item in result.validation["hard_errors"]
    )
