from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db.models import SeedDomain
from app.db.session import create_engine, init_models
from app.normalization import normalize_name
from app.proposals.types import DomainProposalRequest
from app.workflows.domain_judgment import (
    DomainAdmission,
    DomainCharter,
    DomainJudgeService,
    DomainJudgmentOutput,
    DomainSourceNeed,
)


def _output(
    *,
    decision: str = "DOMAIN",
    name: str = "Graph Retrieval",
    keywords: list[str] | None = None,
    adapters: list[str] | None = None,
) -> DomainJudgmentOutput:
    return DomainJudgmentOutput(
        admission=DomainAdmission(
            decision=decision,
            reasons=["理由"],
        ),
        charter=DomainCharter(
            name=name,
            aliases=["GraphRAG", "图检索"],
            description=(
                "Graph Retrieval 研究用图结构组织与检索知识。"
                "它服务于复杂问答与智能体推理。"
            ),
            scope_includes=[
                "知识图谱检索",
                "GraphRAG",
                "图索引",
            ],
            scope_excludes=["纯向量数据库", "通用数据库"],
            keywords=keywords
            or [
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
            preferred_adapters=adapters or ["ARXIV"],
            query_hints=[],
        ),
        rationale="测试判断",
    )


@pytest.fixture
async def session_factory(tmp_path: Path):
    engine = create_engine(tmp_path / "domain-judge.db")
    await init_models(engine)
    factory = async_sessionmaker(
        engine, expire_on_commit=False
    )
    yield factory
    await engine.dispose()


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "domain-judge.db",
        proposal_judgment_timeout_sec=5.0,
    )


@pytest.mark.asyncio
async def test_domain_judgment_accepts_complete_charter(
    tmp_path: Path, session_factory
):
    captured: dict = {}

    async def generate(router, **kwargs):
        captured.update(kwargs)
        return _output()

    service = DomainJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    result = await service.judge(
        DomainProposalRequest(
            name="Graph Retrieval",
            user_intent="持续跟踪 GraphRAG",
        ),
        web_verification={
            "status": "REFERENCES_ONLY",
            "results": [
                {
                    "title": "GraphRAG survey",
                    "url": "https://example.com/graphrag",
                }
            ],
        },
    )
    assert result.decision == "DOMAIN"
    assert result.accepted is True
    assert result.charter is not None
    assert result.charter["name"] == "Graph Retrieval"
    assert result.source_need["query_hints"]
    assert captured["schema"] is DomainJudgmentOutput
    user_payload = json.loads(captured["messages"][1]["content"])
    assert user_payload["web_verification"]["status"] == (
        "REFERENCES_ONLY"
    )


@pytest.mark.asyncio
async def test_domain_judgment_returns_knowledge_point(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _output(decision="KNOWLEDGE_POINT")

    service = DomainJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    result = await service.judge(
        DomainProposalRequest(name="Reranking")
    )
    assert result.decision == "KNOWLEDGE_POINT"
    assert result.accepted is False


@pytest.mark.asyncio
async def test_domain_judgment_needs_fix_for_incomplete_charter(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _output(keywords=["only", "two"])

    service = DomainJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    result = await service.judge(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert result.decision == "NEEDS_FIX"
    assert result.accepted is False
    assert any(
        "关键词" in item
        for item in result.validation["hard_errors"]
    )


@pytest.mark.asyncio
async def test_domain_judgment_needs_fix_for_invalid_adapter(
    tmp_path: Path, session_factory
):
    async def generate(router, **kwargs):
        return _output(adapters=["BOGUS"])

    service = DomainJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    result = await service.judge(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert result.decision == "NEEDS_FIX"
    assert any(
        "适配器" in item
        for item in result.validation["hard_errors"]
    )


@pytest.mark.asyncio
async def test_domain_judgment_detects_existing_domain(
    tmp_path: Path, session_factory
):
    async with session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_existing",
                name="Graph Retrieval",
                normalized_name=normalize_name(
                    "Graph Retrieval"
                ),
                description="existing",
                aliases_json="[]",
                is_active=True,
            )
        )
        await session.commit()

    async def generate(router, **kwargs):
        return _output(name="Graph Retrieval")

    service = DomainJudgeService(
        session_factory,
        None,
        _settings(tmp_path),
        generator=generate,
    )
    result = await service.judge(
        DomainProposalRequest(name="Graph Retrieval")
    )
    assert result.decision == "EXISTING_DOMAIN"
    assert result.related_domain_id == "dom_existing"
    assert result.accepted is False
