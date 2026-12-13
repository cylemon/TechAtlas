from __future__ import annotations

import json
from datetime import timedelta

import pytest
import respx
from asgi_lifespan import LifespanManager
from httpx import Response
from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (
    Entity,
    EvidenceLink,
    KnowledgeIntegration,
    ProposalJudgment,
    Relation,
    SeedDomain,
    Source,
    SourceDomainProcessing,
)
from app.errors import ProviderCallError, ValidationError
from app.providers.service import ResolvedRuntime
from app.workflows.evidence import (
    calc_evidence_grounding,
    evidence_quote_hits,
)
from app.workflows.extraction import ExtractionService
from tests.conftest import TEST_KEY

DOMAIN_ID = "dom_extract"
SOURCE_ID = "src_extract"
EXCERPT = (
    "GRPO is a reinforcement learning algorithm. "
    "GRPO was evaluated on MATH-500."
)


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


def _domain_judgment(name: str = "Knowledge Graph") -> dict:
    return {
        "admission": {
            "decision": "DOMAIN",
            "reasons": ["测试领域判断。"],
        },
        "charter": {
            "name": name,
            "aliases": [name],
            "description": (
                f"{name} 是一个持续演进的技术方向，"
                "具有稳定的研究社区与公开信源。"
            ),
            "scope_includes": [
                "知识图谱",
                "图检索",
                "智能体推理",
            ],
            "scope_excludes": ["通用数据库", "纯营销内容"],
            "keywords": [
                "Knowledge Graph",
                "Graph Retrieval",
                "Agent",
                "Reasoning",
                "GraphRAG",
                "Retrieval",
                "LLM",
                "Index",
            ],
            "core_questions": [
                "图结构如何增强智能体推理？",
                "图检索与向量检索如何结合？",
                "如何评测图检索效果？",
            ],
            "name_basis": "原文术语",
        },
        "source_need": {
            "preferred_adapters": ["ARXIV"],
            "query_hints": ["knowledge graph agent"],
        },
        "rationale": "测试判断。",
    }


class FakeExtractionRouter:
    def __init__(
        self,
        responses: list[object],
        scout_responses: list[object] | None = None,
        orphan_responses: list[object] | None = None,
        domain_responses: list[object] | None = None,
    ) -> None:
        self.responses = list(responses)
        self.scout_responses = list(scout_responses or [])
        self.orphan_responses = list(orphan_responses or [])
        self.domain_responses = list(domain_responses or [])
        self.calls: list[dict] = []

    async def resolve_runtime(self, selection):
        return ResolvedRuntime(
            provider_id="fake",
            provider_type="openai_compatible",
            model_id="fake-model",
            model_display_name="Fake Model",
            endpoint="http://fake.invalid",
            timeout_sec=10,
            config_revision="fake-revision",
        )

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
        is_scout = "领域侦察执行单元" in system
        is_orphan = "图谱路径补全专家" in system
        is_domain_judgment = "领域判断执行单元" in system
        kind = (
            "scout"
            if is_scout
            else "orphan"
            if is_orphan
            else "domain_judgment"
            if is_domain_judgment
            else "extraction"
        )
        self.calls.append(
            {
                "messages": messages,
                "temperature": temperature,
                "selection": selection,
                "kind": kind,
            }
        )
        if is_scout:
            if self.scout_responses:
                response = self.scout_responses.pop(0)
            else:
                response = {"candidates": []}
        elif is_orphan:
            if self.orphan_responses:
                response = self.orphan_responses.pop(0)
            else:
                response = {
                    "can_bridge": False,
                    "bridge_path": [],
                    "inference_rationale": None,
                }
        elif is_domain_judgment:
            if self.domain_responses:
                response = self.domain_responses.pop(0)
            else:
                response = _domain_judgment(
                    name="Knowledge Graph"
                )
        else:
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


def _relevance(is_relevant: bool = True) -> dict:
    return {
        "is_relevant": is_relevant,
        "matched_domain_id": DOMAIN_ID,
        "relevance_score": 0.9 if is_relevant else 0.1,
    }


def _extraction(
    entity_name: str = "GRPO",
    entity_type: str = "TECHNIQUE",
    quote: str = "GRPO is a reinforcement learning algorithm.",
    second_quote: str = "GRPO was evaluated on MATH-500.",
    include_relation: bool = True,
) -> dict:
    entities = [
        {
            "temp_id": "e1",
            "name": entity_name,
            "aliases": [],
            "entity_type": entity_type,
            "custom_label": None,
            "custom_definition": None,
            "evidence_quote": quote,
        }
    ]
    relations: list[dict] = []
    if include_relation:
        entities.append(
            {
                "temp_id": "e2",
                "name": "MATH-500",
                "aliases": [],
                "entity_type": "BENCHMARK",
                "custom_label": None,
                "custom_definition": None,
                "evidence_quote": second_quote,
            }
        )
        relations.append(
            {
                "source_temp_id": "e1",
                "target_temp_id": "e2",
                "relation_type": "EVALUATED_ON",
                "custom_label": None,
                "custom_definition": None,
                "evidence_quote": second_quote,
                "is_direct_statement": True,
            }
        )
    return {"entities": entities, "relations": relations}


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="AI Agent",
                description="关注强化学习与智能体推理。",
                keywords_json='["agent", "reasoning"]',
                core_questions_json='["哪些推理范式正在替代 PPO？"]',
                is_active=True,
            )
        )
        session.add(
            Source(
                id=SOURCE_ID,
                source_kind="ARXIV",
                external_id="2601.00001",
                title="GRPO evaluated on MATH-500",
                url="https://arxiv.org/abs/2601.00001",
                raw_content_hash="hash-extraction",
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


def _service(
    app,
    router,
    *,
    runs: int = 1,
    integration_enqueuer=None,
) -> ExtractionService:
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
        integration_enqueuer=integration_enqueuer,
    )


async def _row(app) -> SourceDomainProcessing:
    async with app.state.session_factory() as session:
        row = await session.get(
            SourceDomainProcessing, (SOURCE_ID, DOMAIN_ID)
        )
        assert row is not None
        return row


async def _count(app, model) -> int:
    async with app.state.session_factory() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(model)
            )
            or 0
        )


async def test_run_extraction_is_background_only(running_app) -> None:
    app = running_app
    capability = app.state.capability_registry.get("run_extraction")
    assert capability is not None
    assert capability.spec.effect == "WRITE_AUTO"
    assert "AGENT" not in capability.spec.triggers
    tool_names = {
        tool["function"]["name"]
        for tool in app.state.tool_registry.tool_schemas()
    }
    assert "run_extraction" not in tool_names


async def test_extraction_rejects_relation_type_mismatch(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    output = {
        "entities": [
            {
                "temp_id": "e1",
                "name": "GRPO",
                "aliases": [],
                "entity_type": "TECHNIQUE",
                "custom_label": None,
                "custom_definition": None,
                "evidence_quote": (
                    "GRPO is a reinforcement learning algorithm."
                ),
            },
            {
                "temp_id": "e2",
                "name": "MATH-500",
                "aliases": [],
                "entity_type": "BENCHMARK",
                "custom_label": None,
                "custom_definition": None,
                "evidence_quote": "GRPO was evaluated on MATH-500.",
            },
        ],
        "relations": [
            {
                "source_temp_id": "e1",
                "target_temp_id": "e2",
                "relation_type": "APPLIES_TO",
                "custom_label": None,
                "custom_definition": None,
                "evidence_quote": "GRPO was evaluated on MATH-500.",
                "is_direct_statement": True,
            }
        ],
    }
    router = FakeExtractionRouter([_relevance(), output])
    result = await _service(app, router).process_row(
        SOURCE_ID, DOMAIN_ID
    )

    assert result["status"] == "DONE"
    assert result["relations_created"] == 0
    assert result["rejected_relation_count"] == 1
    assert (
        result["rejection_reasons"]["RELATION_TARGET_TYPE_MISMATCH"]
        == 1
    )


async def test_relevance_filter_skips_irrelevant_source(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    router = FakeExtractionRouter([_relevance(False)])
    summary = await _service(app, router).run_pending()

    assert summary == {
        "processed": 1,
        "done": 0,
        "skipped": 1,
        "failed": 0,
        "no_model": False,
    }
    row = await _row(app)
    assert row.status == "SKIPPED"
    assert row.last_error is None
    assert row.next_retry_at is None
    assert await _count(app, Entity) == 0


async def test_extraction_writes_entities_relations_and_evidence(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    router = FakeExtractionRouter(
        [_relevance(), _extraction(), _extraction(), _extraction()]
    )
    summary = await _service(app, router, runs=3).run_pending()

    assert summary["done"] == 1
    assert summary["failed"] == 0
    row = await _row(app)
    assert row.status == "DONE"
    assert row.attempts == 0

    async with app.state.session_factory() as session:
        entities = (
            await session.execute(
                select(Entity).order_by(Entity.normalized_name)
            )
        ).scalars().all()
        relations = (
            await session.execute(select(Relation))
        ).scalars().all()
        links = (
            await session.execute(select(EvidenceLink))
        ).scalars().all()
        judgments = (
            await session.execute(select(ProposalJudgment))
        ).scalars().all()
        integrations = (
            await session.execute(select(KnowledgeIntegration))
        ).scalars().all()

    assert [entity.normalized_name for entity in entities] == [
        "grpo",
        "math500",
    ]
    assert all(
        entity.status == "PENDING_ADMISSION" for entity in entities
    )
    assert all(entity.is_inferred is False for entity in entities)
    assert all(entity.is_orphan is False for entity in entities)
    assert all(entity.self_consistency == 1.0 for entity in entities)
    assert all(entity.evidence_grounding == 1.0 for entity in entities)
    assert all(entity.confidence_score == 1.0 for entity in entities)
    assert all(entity.judgment_id for entity in entities)

    assert len(relations) == 1
    relation = relations[0]
    assert relation.relation_type == "EVALUATED_ON"
    assert relation.status == "PENDING_ADMISSION"
    assert relation.is_inferred is False
    assert relation.self_consistency == 1.0
    assert relation.judgment_id

    assert sorted(link.target_type for link in links) == [
        "ENTITY",
        "ENTITY",
        "RELATION",
    ]
    assert all(link.source_id == SOURCE_ID for link in links)
    assert all(
        link.verification_url == "https://arxiv.org/abs/2601.00001"
        for link in links
    )
    assert {judgment.status for judgment in judgments} == {
        "ACCEPTED"
    }
    assert {judgment.origin for judgment in judgments} == {
        "EXTRACTION"
    }
    assert {judgment.trust_mode for judgment in judgments} == {
        "EVIDENCE_GATED"
    }
    assert {
        integration.status for integration in integrations
    } == {"NOT_STARTED"}
    assert {integration.item_type for integration in integrations} == {
        "ENTITY",
        "RELATION",
    }


async def test_extraction_enqueues_integration_for_candidates(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    calls: list[dict] = []

    async def enqueue(**kwargs) -> dict:
        calls.append(kwargs)
        return {
            "queued": len(kwargs.get("item_ids") or []),
            "job_ids": ["job_integration"],
        }

    router = FakeExtractionRouter(
        [_relevance(), _extraction()]
    )
    summary = await _service(
        app, router, integration_enqueuer=enqueue
    ).run_pending()
    assert summary["done"] == 1
    assert len(calls) == 1
    async with app.state.session_factory() as session:
        expected_ids = set(
            (
                await session.execute(select(Entity.id))
            ).scalars().all()
        ) | set(
            (
                await session.execute(select(Relation.id))
            ).scalars().all()
        )
    assert set(calls[0]["item_ids"]) == expected_ids
    assert calls[0]["domain_id"] == DOMAIN_ID
    assert len(expected_ids) == 3


async def test_ungrounded_evidence_is_rejected(running_app) -> None:
    app = running_app
    await _seed(app)
    router = FakeExtractionRouter(
        [
            _relevance(),
            _extraction(
                quote="GRPO is a graph neural network.",
                second_quote="MATH-500 is a graph database.",
            ),
            _extraction(
                quote="GRPO is a graph neural network.",
                second_quote="MATH-500 is a graph database.",
            ),
            _extraction(
                quote="GRPO is a graph neural network.",
                second_quote="MATH-500 is a graph database.",
            ),
        ]
    )
    summary = await _service(app, router, runs=3).run_pending()

    assert summary["done"] == 1
    row = await _row(app)
    assert row.status == "DONE"
    assert await _count(app, Entity) == 0
    assert await _count(app, Relation) == 0
    assert await _count(app, EvidenceLink) == 0
    assert await _count(app, KnowledgeIntegration) == 0
    async with app.state.session_factory() as session:
        judgments = (
            await session.execute(select(ProposalJudgment))
        ).scalars().all()
    assert judgments
    assert {judgment.status for judgment in judgments} == {
        "NEEDS_FIX"
    }
    assert all(judgment.pending_item_id is None for judgment in judgments)
    evidence_json = " ".join(
        judgment.user_evidence_json or ""
        for judgment in judgments
    )
    assert "GRPO is a graph neural network." in evidence_json
    assert "MATH-500 is a graph database." in evidence_json


async def test_existing_type_conflict_is_rejected(running_app) -> None:
    app = running_app
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_existing",
                domain_id=DOMAIN_ID,
                name="GRPO",
                normalized_name="grpo",
                entity_type="CONCEPT",
                status="VERIFIED",
            )
        )
        await session.commit()

    router = FakeExtractionRouter(
        [_relevance(), _extraction(), _extraction(), _extraction()]
    )
    summary = await _service(app, router, runs=3).run_pending()

    assert summary["done"] == 1
    async with app.state.session_factory() as session:
        existing = await session.get(Entity, "ent_existing")
        assert existing is not None
        assert existing.entity_type == "CONCEPT"
        math = await session.scalar(
            select(Entity).where(Entity.normalized_name == "math500")
        )
    assert math is not None
    assert await _count(app, Relation) == 0


async def test_failed_row_retries_with_backoff(running_app) -> None:
    app = running_app
    await _seed(app)
    router = FakeExtractionRouter([ProviderCallError("模型超时")])
    service = _service(app, router)
    summary = await service.run_pending()

    assert summary["failed"] == 1
    row = await _row(app)
    assert row.status == "FAILED"
    assert row.attempts == 1
    assert row.last_error
    assert row.next_retry_at is not None

    async with app.state.session_factory() as session:
        current = await session.get(
            SourceDomainProcessing, (SOURCE_ID, DOMAIN_ID)
        )
        assert current is not None
        current.next_retry_at = utcnow() - timedelta(seconds=1)
        await session.commit()

    router.responses = [_relevance(), _extraction()]
    summary = await service.run_pending()
    assert summary["done"] == 1
    row = await _row(app)
    assert row.status == "DONE"
    assert row.attempts == 1
    assert await _count(app, Entity) == 2


async def test_no_model_leaves_rows_pending(running_app) -> None:
    app = running_app
    await _seed(app)

    class NoModelRouter(FakeExtractionRouter):
        async def resolve_runtime(self, selection):
            raise ValidationError("没有可用模型。")

    summary = await _service(app, NoModelRouter([])).run_pending()
    assert summary["no_model"] is True
    assert summary["processed"] == 0
    row = await _row(app)
    assert row.status == "PENDING"


async def test_extraction_uses_real_provider_router(client, app) -> None:
    await _seed(app)

    def completion(request) -> Response:
        payload = json.loads(request.content)
        system = payload["messages"][0]["content"]
        if "领域侦察执行单元" in system:
            content = json.dumps({"candidates": []}, ensure_ascii=False)
        elif "图谱路径补全专家" in system:
            content = json.dumps(
                {
                    "can_bridge": False,
                    "bridge_path": [],
                    "inference_rationale": None,
                },
                ensure_ascii=False,
            )
        elif "领域相关性过滤器" in system:
            content = json.dumps(_relevance(), ensure_ascii=False)
        else:
            content = json.dumps(_extraction(), ensure_ascii=False)
        return Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {},
            },
        )

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.deepseek.com/models").mock(
            return_value=Response(
                200, json={"data": [{"id": "deepseek-chat"}]}
            )
        )
        saved = await client.put(
            "/api/v1/providers/deepseek/key",
            json={"api_key": TEST_KEY},
        )
        assert saved.status_code == 200, saved.text
        selected = await client.patch(
            "/api/v1/providers/deepseek",
            json={
                "models": [
                    {"model_id": "deepseek-chat", "is_selected": True}
                ]
            },
        )
        assert selected.status_code == 200, selected.text
        mock.post("https://api.deepseek.com/chat/completions").mock(
            side_effect=completion
        )

        summary = await _service(
            app, app.state.provider_router
        ).run_pending()

    assert summary["done"] == 1
    assert summary["failed"] == 0
    assert await _count(app, Entity) == 2
    assert await _count(app, Relation) == 1


def test_normalization_and_evidence_gate() -> None:
    from app.normalization import normalize_name

    assert evidence_quote_hits(
        "GRPO was evaluated on MATH-500.",
        EXCERPT,
    )
    assert not evidence_quote_hits(
        "GRPO is a graph neural network.",
        EXCERPT,
    )
    assert calc_evidence_grounding(
        "GRPO was evaluated on MATH-500.",
        EXCERPT,
    ) == 1.0
    assert normalize_name("FlashAttention-3") == normalize_name(
        "FlashAttention 3"
    )
    assert normalize_name("C++") != normalize_name("C")
    assert normalize_name("C#") != normalize_name("C")
