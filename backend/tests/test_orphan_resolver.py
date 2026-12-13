from __future__ import annotations

import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from app.capabilities.base import CapabilityContext
from app.capabilities.builtin import ResolveOrphansInput
from app.db.models import (
    Entity,
    EvidenceLink,
    Relation,
    SeedDomain,
    Source,
    SourceDomainProcessing,
)
from app.errors import ProviderCallError
from app.workflows.orphan_resolver import OrphanResolverService
from tests.test_extraction import FakeExtractionRouter

DOMAIN_ID = "dom_orphan"
SOURCE_ID = "src_orphan"
EXCERPT = (
    "GRPO is a reinforcement learning algorithm. "
    "GRPO was evaluated on MATH-500."
)


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


def _bridge_plan(
    *,
    bridge_name: str = "Policy Optimization",
    final_target: str = "MATH-500",
) -> dict:
    return {
        "can_bridge": True,
        "bridge_path": [
            {
                "source_name": "GRPO",
                "relation_type": "DEPENDS_ON",
                "target_name": bridge_name,
                "bridge_node_type": "CONCEPT",
                "rationale": "GRPO 依赖策略优化来稳定训练。",
            },
            {
                "source_name": bridge_name,
                "relation_type": "EVALUATED_ON",
                "target_name": final_target,
                "bridge_node_type": None,
                "rationale": "策略优化类方法通常在该基准上评测。",
            },
        ],
        "inference_rationale": (
            "GRPO 属于策略优化技术，并与 MATH-500 评测体系相连。"
        ),
    }


async def _seed(app, *, with_anchors: bool = True) -> None:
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
                external_id="2601.00002",
                title="GRPO evaluated on MATH-500",
                url="https://arxiv.org/abs/2601.00002",
                raw_content_hash="hash-orphan",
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
        if with_anchors:
            session.add_all(
                [
                    Entity(
                        id="ent_anchor_rl",
                        domain_id=DOMAIN_ID,
                        name="Reinforcement Learning",
                        normalized_name="reinforcementlearning",
                        entity_type="CONCEPT",
                        confidence_score=0.9,
                        status="VERIFIED",
                    ),
                    Entity(
                        id="ent_anchor_math",
                        domain_id=DOMAIN_ID,
                        name="MATH-500",
                        normalized_name="math500",
                        entity_type="BENCHMARK",
                        confidence_score=0.9,
                        status="VERIFIED",
                    ),
                ]
            )
            await session.flush()
            session.add(
                Relation(
                    id="rel_anchor_fact",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_anchor_rl",
                    target_entity_id="ent_anchor_math",
                    relation_type="APPLIES_TO",
                    confidence_score=0.9,
                    status="VERIFIED",
                )
            )
        await session.commit()


async def _entities(app) -> dict[str, Entity]:
    async with app.state.session_factory() as session:
        rows = (
            await session.execute(select(Entity))
        ).scalars().all()
    return {row.normalized_name: row for row in rows}


async def _relations(app) -> list[Relation]:
    async with app.state.session_factory() as session:
        return list(
            (await session.execute(select(Relation))).scalars().all()
        )


async def _seed_orphan(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_grpo",
                domain_id=DOMAIN_ID,
                name="GRPO",
                normalized_name="grpo",
                entity_type="TECHNIQUE",
                is_inferred=False,
                is_orphan=True,
                proposed_by="EXTRACTION",
                status="VERIFIED",
            )
        )
        await session.commit()


async def _resolve(app, router) -> dict:
    service = OrphanResolverService(
        app.state.session_factory,
        router,
        app.state.settings,
    )
    return await service.resolve_for_entities(
        domain_id=DOMAIN_ID,
        entity_ids=["ent_grpo"],
    )


async def test_resolver_writes_two_hop_ai_inferred_bridge(client, app) -> None:
    await _seed(app)
    await _seed_orphan(app)
    router = FakeExtractionRouter(
        [],
        orphan_responses=[_bridge_plan()],
    )
    result = await _resolve(app, router)
    assert result["resolved"] == 1
    assert result["created_entities"] == 1
    assert result["created_relations"] == 2

    entities = await _entities(app)
    assert set(entities) == {
        "reinforcementlearning",
        "math500",
        "grpo",
        "policyoptimization",
    }
    grpo = entities["grpo"]
    bridge = entities["policyoptimization"]
    assert grpo.is_orphan is False
    assert grpo.is_inferred is False
    assert bridge.is_inferred is True
    assert bridge.is_orphan is False
    assert bridge.entity_type == "CONCEPT"
    assert "策略优化" in (bridge.inference_rationale or "")

    relations = await _relations(app)
    inferred = [row for row in relations if row.is_inferred]
    assert len(inferred) == 2
    assert {row.relation_type for row in inferred} == {
        "DEPENDS_ON",
        "EVALUATED_ON",
    }
    assert all(
        "策略优化" in (row.inference_rationale or "")
        for row in inferred
    )
    assert all(row.confidence_score == 0.0 for row in inferred)

    async with app.state.session_factory() as session:
        inferred_links = int(
            await session.scalar(
                select(func.count())
                .select_from(EvidenceLink)
                .where(
                    EvidenceLink.target_type == "RELATION",
                    EvidenceLink.target_id.in_(
                        [row.id for row in inferred]
                    ),
                )
            )
            or 0
        )
    assert inferred_links == 0

    response = await client.get(
        "/api/v1/graph",
        params={"domain_id": DOMAIN_ID, "include_inferred": True},
    )
    assert response.status_code == 200, response.text
    graph = response.json()["data"]
    assert graph["orphan_count"] == 0
    assert any(node["is_inferred"] for node in graph["nodes"])
    assert any(edge["is_inferred"] for edge in graph["edges"])


async def test_resolver_keeps_orphan_when_model_declines(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    await _seed_orphan(app)
    router = FakeExtractionRouter([])
    result = await _resolve(app, router)
    assert result["kept"] == 1

    entities = await _entities(app)
    assert entities["grpo"].is_orphan is True
    assert all(
        entity.is_inferred is False
        for entity in entities.values()
    )
    assert all(
        relation.is_inferred is False
        for relation in await _relations(app)
    )


async def test_resolver_rejects_path_not_ending_at_anchor(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    await _seed_orphan(app)
    router = FakeExtractionRouter(
        [],
        orphan_responses=[
            {
                "can_bridge": True,
                "bridge_path": [
                    {
                        "source_name": "GRPO",
                        "relation_type": "DEPENDS_ON",
                        "target_name": "Unknown Anchor",
                        "bridge_node_type": None,
                        "rationale": "没有可解释依据的连接。",
                    }
                ],
                "inference_rationale": "尝试连接但未命中候选锚点。",
            }
        ],
    )
    result = await _resolve(app, router)
    assert result["invalid"] == 1

    entities = await _entities(app)
    assert entities["grpo"].is_orphan is True
    assert "unknownanchor" not in entities
    assert all(
        relation.is_inferred is False
        for relation in await _relations(app)
    )


async def test_resolver_failure_keeps_orphan(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    await _seed_orphan(app)
    router = FakeExtractionRouter(
        [],
        orphan_responses=[ProviderCallError("模型超时")],
    )
    result = await _resolve(app, router)
    assert result["failed"] == 1
    assert (await _entities(app))["grpo"].is_orphan is True


async def test_resolver_without_anchors_skips_model(
    running_app,
) -> None:
    app = running_app
    await _seed(app, with_anchors=False)
    await _seed_orphan(app)
    router = FakeExtractionRouter([])
    result = await _resolve(app, router)
    assert result["no_anchor"] == 1
    assert [
        call for call in router.calls if call["kind"] == "orphan"
    ] == []
    assert (await _entities(app))["grpo"].is_orphan is True


async def test_resolver_uses_domain_root_as_fallback_anchor(
    running_app,
) -> None:
    app = running_app
    await _seed(app, with_anchors=False)
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_domain_root",
                domain_id=DOMAIN_ID,
                name="AI Agent",
                normalized_name="aiagent",
                entity_type="CONCEPT",
                is_root=True,
                is_orphan=False,
                status="VERIFIED",
            )
        )
        await session.commit()

    await _seed_orphan(app)
    router = FakeExtractionRouter(
        [],
        orphan_responses=[
            {
                "can_bridge": True,
                "bridge_path": [
                    {
                        "source_name": "GRPO",
                        "relation_type": "APPLIES_TO",
                        "target_name": "AI Agent",
                        "bridge_node_type": None,
                        "rationale": (
                            "GRPO 是智能体推理常用的强化学习算法。"
                        ),
                    }
                ],
                "inference_rationale": (
                    "GRPO 可应用于 AI Agent 领域的推理任务。"
                ),
            }
        ],
    )
    result = await _resolve(app, router)
    assert result["no_anchor"] == 0
    assert result["resolved"] == 1
    assert result["created_relations"] == 1

    entities = await _entities(app)
    assert entities["grpo"].is_orphan is False
    assert entities["aiagent"].is_root is True
    relations = await _relations(app)
    assert len(relations) == 1
    assert relations[0].is_inferred is True
    # The domain root is an anchor, not a technical object: membership must
    # be recorded as IN_DOMAIN even when the model proposes APPLIES_TO.
    assert relations[0].relation_type == "IN_DOMAIN"


async def test_resolver_reuses_existing_bridge_node(running_app) -> None:
    app = running_app
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_existing_bridge",
                domain_id=DOMAIN_ID,
                name="Policy Optimization",
                normalized_name="policyoptimization",
                entity_type="CONCEPT",
                is_orphan=True,
                status="VERIFIED",
            )
        )
        await session.commit()

    await _seed_orphan(app)
    router = FakeExtractionRouter(
        [],
        orphan_responses=[_bridge_plan()],
    )
    result = await _resolve(app, router)
    assert result["created_entities"] == 0
    assert result["created_relations"] == 2

    entities = await _entities(app)
    bridge = entities["policyoptimization"]
    assert bridge.id == "ent_existing_bridge"
    assert bridge.is_inferred is False
    assert bridge.is_orphan is False
    assert entities["grpo"].is_orphan is False


async def test_resolve_orphans_capability_is_event_only(
    running_app,
) -> None:
    app = running_app
    capability = app.state.capability_registry.get("resolve_orphans")
    assert capability is not None
    assert capability.spec.effect == "WRITE_AUTO"
    assert capability.spec.triggers == frozenset(
        {"EVENT", "SCHEDULER"}
    )
    tool_names = {
        tool["function"]["name"]
        for tool in app.state.tool_registry.tool_schemas()
    }
    assert "resolve_orphans" not in tool_names

    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_capability_orphan",
                domain_id=DOMAIN_ID,
                name="GRPO",
                normalized_name="grpo",
                entity_type="TECHNIQUE",
                is_orphan=True,
                status="VERIFIED",
            )
        )
        await session.flush()
        session.add(
            EvidenceLink(
                id="link_capability_orphan",
                target_type="ENTITY",
                target_id="ent_capability_orphan",
                source_id=SOURCE_ID,
                evidence_quote=(
                    "GRPO is a reinforcement learning algorithm."
                ),
            )
        )
        await session.commit()

    router = FakeExtractionRouter(
        [],
        orphan_responses=[_bridge_plan()],
    )
    ctx = CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=router,
        settings=app.state.settings,
    )
    result = await app.state.tool_registry.run_capability(
        "resolve_orphans",
        ResolveOrphansInput(
            domain_id=DOMAIN_ID,
            entity_ids=["ent_capability_orphan"],
        ),
        ctx,
    )
    assert result["resolved"] == 1
    assert (await _entities(app))["grpo"].is_orphan is False
