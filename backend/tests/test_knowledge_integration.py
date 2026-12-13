from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import (
    BackgroundJob,
    Entity,
    KnowledgeIntegration,
    Relation,
    SeedDomain,
)
from app.db.session import create_engine, init_models
from app.normalization import normalize_name
from app.services.background_jobs import BackgroundJobService
from app.services.knowledge_candidates import (
    KnowledgeCandidateService,
)
from app.services.knowledge_integration import (
    KnowledgeIntegrationWriter,
)
from app.workflows.knowledge_integration import (
    KnowledgeIntegrationPlanner,
    KnowledgeIntegrationRunner,
)
from app.workflows.orphan_resolver import OrphanResolverService
from app.workflows.relation_review import RelationReviewService

DOMAIN_ID = "dom_ki"


class FakeStructuredRouter:
    def __init__(
        self,
        *,
        bridge: dict | Exception | None = None,
        replacement: dict | Exception | None = None,
    ) -> None:
        self.bridge = bridge
        self.replacement = replacement
        self.calls: list[str] = []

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
            str(messages[0].get("content", ""))
            if messages
            else ""
        )
        if "图谱路径补全专家" in system:
            kind = "bridge"
            response = self.bridge
        elif "图谱关系复核专家" in system:
            kind = "replacement"
            response = self.replacement
        else:
            raise AssertionError(f"未知的结构化请求：{system[:80]}")
        self.calls.append(kind)
        if isinstance(response, Exception):
            raise response
        if response is None:
            response = (
                {
                    "can_bridge": False,
                    "bridge_path": [],
                    "inference_rationale": None,
                }
                if kind == "bridge"
                else {
                    "keep_direct": True,
                    "replacement_path": [],
                    "inference_rationale": None,
                }
            )
        return {
            "content": json.dumps(
                response, ensure_ascii=False
            ),
            "tool_calls": [],
            "finish_reason": "stop",
            "usage": None,
        }


def _bridge_plan() -> dict:
    return {
        "can_bridge": True,
        "bridge_path": [
            {
                "source_name": "GRPO",
                "relation_type": "DEPENDS_ON",
                "target_name": "Policy Optimization",
                "bridge_node_type": "CONCEPT",
                "rationale": "GRPO 依赖策略优化。",
            },
            {
                "source_name": "Policy Optimization",
                "relation_type": "EVALUATED_ON",
                "target_name": "MATH-500",
                "bridge_node_type": None,
                "rationale": "策略优化方法在该基准上评测。",
            },
        ],
        "inference_rationale": (
            "GRPO 通过策略优化与评测基准相连。"
        ),
    }


def _replacement_plan() -> dict:
    return {
        "keep_direct": False,
        "replacement_path": [
            {
                "source_name": "Alpha",
                "relation_type": "DEPENDS_ON",
                "target_name": "Middle",
                "rationale": "Alpha 依赖 Middle。",
            },
            {
                "source_name": "Middle",
                "relation_type": "DEPENDS_ON",
                "target_name": "Beta",
                "rationale": "Middle 依赖 Beta。",
            },
        ],
        "inference_rationale": "经过 Middle 的路径更准确。",
    }


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "integration.db",
        orphan_resolver_timeout_sec=5.0,
        knowledge_integration_concurrency=2,
        knowledge_integration_enqueue_limit=10,
    )


async def _seed(session_factory) -> None:
    async with session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="AI Agent",
                description="候选知识整合测试。",
                is_active=True,
            )
        )
        await session.flush()
        session.add_all(
            [
                Entity(
                    id="ent_ki_root",
                    domain_id=DOMAIN_ID,
                    name="AI Agent",
                    normalized_name=normalize_name("AI Agent"),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_root=True,
                    is_orphan=False,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_ki_rl",
                    domain_id=DOMAIN_ID,
                    name="Reinforcement Learning",
                    normalized_name=normalize_name(
                        "Reinforcement Learning"
                    ),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_orphan=False,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_ki_math",
                    domain_id=DOMAIN_ID,
                    name="MATH-500",
                    normalized_name=normalize_name("MATH-500"),
                    aliases_json="[]",
                    entity_type="BENCHMARK",
                    is_orphan=False,
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add(
            Relation(
                id="rel_ki_anchor",
                domain_id=DOMAIN_ID,
                source_entity_id="ent_ki_rl",
                target_entity_id="ent_ki_math",
                relation_type="EVALUATED_ON",
                status="VERIFIED",
            )
        )
        await session.commit()


async def _add_pending_entity(session_factory) -> None:
    async with session_factory() as session:
        session.add(
            Entity(
                id="ent_ki_grpo",
                domain_id=DOMAIN_ID,
                name="GRPO",
                normalized_name=normalize_name("GRPO"),
                aliases_json="[]",
                entity_type="CONCEPT",
                is_inferred=False,
                is_orphan=True,
                status="PENDING_ADMISSION",
            )
        )
        await session.commit()


@pytest.fixture
async def session_factory(tmp_path: Path):
    engine = create_engine(tmp_path / "integration.db")
    await init_models(engine)
    factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    await _seed(factory)
    yield factory
    await engine.dispose()


def _runner(
    tmp_path: Path,
    session_factory,
    router,
) -> tuple[KnowledgeIntegrationRunner, RelationReviewService]:
    settings = _settings(tmp_path)
    orphan_resolver = OrphanResolverService(
        session_factory, router, settings
    )
    relation_review = RelationReviewService(
        session_factory, router, settings
    )
    planner = KnowledgeIntegrationPlanner(
        session_factory,
        router,
        settings,
        orphan_resolver=orphan_resolver,
        relation_review=relation_review,
    )
    runner = KnowledgeIntegrationRunner(
        session_factory,
        planner,
        BackgroundJobService(session_factory),
        settings,
    )
    return runner, relation_review


@pytest.mark.asyncio
async def test_plan_preview_does_not_write_graph_then_accept_applies(
    tmp_path: Path, session_factory
) -> None:
    await _add_pending_entity(session_factory)
    router = FakeStructuredRouter(bridge=_bridge_plan())
    runner, relation_review = _runner(
        tmp_path, session_factory, router
    )
    queued = await runner.enqueue_due()
    assert queued["queued"] == 1
    summary = await runner.run_pending()
    assert summary["completed"] == 1

    async with session_factory() as session:
        integration = await session.get(
            KnowledgeIntegration, "ent_ki_grpo"
        )
        assert integration is not None
        assert integration.status == "READY"
        preview = json.loads(integration.preview_json)
        entity_count = int(
            await session.scalar(
                select(func.count()).select_from(Entity)
            )
            or 0
        )
        relation_count = int(
            await session.scalar(
                select(func.count()).select_from(Relation)
            )
            or 0
        )
    assert entity_count == 4
    assert relation_count == 1
    assert len(preview["proposed_nodes"]) == 1
    assert len(preview["proposed_relations"]) == 2
    assert preview["proposed_paths"]
    assert preview["proposed_nodes"][0]["name"] == (
        "Policy Optimization"
    )

    writer = KnowledgeIntegrationWriter(
        session_factory,
        relation_review=relation_review,
    )
    service = KnowledgeCandidateService(
        session_factory, writer=writer
    )
    result = await service.accept(
        DOMAIN_ID,
        entity_ids=["ent_ki_grpo"],
        relation_ids=[],
    )
    assert result["created_entity_ids"]
    assert len(result["created_relation_ids"]) == 2

    async with session_factory() as session:
        pending = await session.get(Entity, "ent_ki_grpo")
        assert pending is not None
        assert pending.status == "VERIFIED"
        assert pending.is_orphan is False
        bridge = (
            await session.execute(
                select(Entity).where(
                    Entity.domain_id == DOMAIN_ID,
                    Entity.name == "Policy Optimization",
                )
            )
        ).scalars().first()
        assert bridge is not None
        assert bridge.is_inferred is True
        assert bridge.proposed_by == "ATLAS_BRIDGE"
        inferred = (
            await session.execute(
                select(Relation).where(
                    Relation.domain_id == DOMAIN_ID,
                    Relation.is_inferred.is_(True),
                    Relation.status == "VERIFIED",
                )
            )
        ).scalars().all()
        assert len(inferred) == 2


@pytest.mark.asyncio
async def test_enqueue_due_skips_rows_with_active_jobs(
    tmp_path: Path, session_factory
) -> None:
    async with session_factory() as session:
        session.add_all(
            [
                Entity(
                    id=f"ent_ki_batch_{index}",
                    domain_id=DOMAIN_ID,
                    name=f"Batch Node {index}",
                    normalized_name=normalize_name(
                        f"Batch Node {index}"
                    ),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_orphan=True,
                    status="PENDING_ADMISSION",
                )
                for index in range(3)
            ]
        )
        await session.commit()
    runner, _relation_review = _runner(
        tmp_path, session_factory, FakeStructuredRouter()
    )
    first = await runner.enqueue_due()
    second = await runner.enqueue_due()
    assert first["queued"] == 3
    assert second["queued"] == 0
    async with session_factory() as session:
        job_count = int(
            await session.scalar(
                select(func.count())
                .select_from(BackgroundJob)
                .where(
                    BackgroundJob.job_type
                    == "KNOWLEDGE_INTEGRATION"
                )
            )
            or 0
        )
        assert job_count == 3


@pytest.mark.asyncio
async def test_integration_failure_can_be_retried(
    tmp_path: Path, session_factory
) -> None:
    await _add_pending_entity(session_factory)
    router = FakeStructuredRouter(
        bridge=RuntimeError("model offline")
    )
    runner, _relation_review = _runner(
        tmp_path, session_factory, router
    )
    job = await runner.enqueue_item(
        "ent_ki_grpo", trigger_source="MANUAL"
    )
    summary = await runner.run_pending()
    assert summary["failed"] == 1
    async with session_factory() as session:
        integration = await session.get(
            KnowledgeIntegration, "ent_ki_grpo"
        )
        assert integration is not None
        assert integration.status == "FAILED"
        assert integration.error_message
        assert integration.attempts == 1
        job_row = await session.get(BackgroundJob, job["job_id"])
        assert job_row is not None
        assert job_row.status == "FAILED"

    router.bridge = _bridge_plan()
    await runner.enqueue_item(
        "ent_ki_grpo", trigger_source="MANUAL"
    )
    summary = await runner.run_pending()
    assert summary["completed"] == 1
    async with session_factory() as session:
        integration = await session.get(
            KnowledgeIntegration, "ent_ki_grpo"
        )
        assert integration is not None
        assert integration.status == "READY"
        assert integration.attempts == 2


@pytest.mark.asyncio
async def test_relation_replacement_preview_and_apply(
    tmp_path: Path, session_factory
) -> None:
    async with session_factory() as session:
        session.add_all(
            [
                Entity(
                    id="ent_ki_alpha",
                    domain_id=DOMAIN_ID,
                    name="Alpha",
                    normalized_name=normalize_name("Alpha"),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_orphan=False,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_ki_beta",
                    domain_id=DOMAIN_ID,
                    name="Beta",
                    normalized_name=normalize_name("Beta"),
                    aliases_json="[]",
                    entity_type="TOOL",
                    is_orphan=False,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_ki_middle",
                    domain_id=DOMAIN_ID,
                    name="Middle",
                    normalized_name=normalize_name("Middle"),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_orphan=False,
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Relation(
                    id="rel_ki_alpha_middle",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_ki_alpha",
                    target_entity_id="ent_ki_middle",
                    relation_type="DEPENDS_ON",
                    status="VERIFIED",
                ),
                Relation(
                    id="rel_ki_middle_beta",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_ki_middle",
                    target_entity_id="ent_ki_beta",
                    relation_type="DEPENDS_ON",
                    status="VERIFIED",
                ),
                Relation(
                    id="rel_ki_alpha_beta",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_ki_alpha",
                    target_entity_id="ent_ki_beta",
                    relation_type="DEPENDS_ON",
                    status="PENDING_ADMISSION",
                    is_inferred=True,
                ),
            ]
        )
        await session.commit()

    router = FakeStructuredRouter(
        replacement=_replacement_plan()
    )
    runner, relation_review = _runner(
        tmp_path, session_factory, router
    )
    job = await runner.enqueue_item(
        "rel_ki_alpha_beta", trigger_source="MANUAL"
    )
    summary = await runner.run_pending()
    assert summary["completed"] == 1
    async with session_factory() as session:
        integration = await session.get(
            KnowledgeIntegration, "rel_ki_alpha_beta"
        )
        assert integration is not None
        assert integration.status == "READY"
        preview = json.loads(integration.preview_json)
        assert len(preview["proposed_replacements"]) == 1
        assert preview["model_mode"] == "LLM_REPLACEMENT"
        current = await session.get(
            Relation, "rel_ki_alpha_beta"
        )
        assert current is not None
        assert current.status == "PENDING_ADMISSION"
        relation_count = int(
            await session.scalar(
                select(func.count()).select_from(Relation)
            )
            or 0
        )
        assert relation_count == 4

    writer = KnowledgeIntegrationWriter(
        session_factory,
        relation_review=relation_review,
    )
    service = KnowledgeCandidateService(
        session_factory, writer=writer
    )
    result = await service.accept(
        DOMAIN_ID,
        entity_ids=[],
        relation_ids=["rel_ki_alpha_beta"],
        decisions=[
            {
                "item_type": "RELATION",
                "item_id": "rel_ki_alpha_beta",
                "mode": "INTEGRATE",
                "accepted_proposal_ids": ["prep_1"],
            }
        ],
    )
    assert result["accepted_relation_ids"] == [
        "rel_ki_alpha_beta"
    ]
    assert result["replaced_relation_ids"] == [
        "rel_ki_alpha_beta"
    ]
    assert set(result["replacement_relation_ids"]) == {
        "rel_ki_alpha_middle",
        "rel_ki_middle_beta",
    }
    async with session_factory() as session:
        current = await session.get(
            Relation, "rel_ki_alpha_beta"
        )
        assert current is not None
        assert current.status == "VERIFIED"
        assert current.superseded_at is not None
        assert current.superseded_by_relation_id == (
            "rel_ki_alpha_middle"
        )
        integration = await session.get(
            KnowledgeIntegration, "rel_ki_alpha_beta"
        )
        assert integration is not None
        assert integration.status == "ACCEPTED"
        job_row = await session.get(BackgroundJob, job["job_id"])
        assert job_row is not None
        assert job_row.status == "COMPLETED"
        assert job_row.finished_at is not None
        assert isinstance(job_row.finished_at, datetime)
        assert job_row.finished_at.tzinfo is None
