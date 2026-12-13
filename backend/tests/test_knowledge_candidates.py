from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import (
    BackgroundJob,
    Entity,
    KnowledgeIntegration,
    ProposalJudgment,
    Relation,
    SeedDomain,
)
from app.db.session import create_engine, init_models
from app.errors import ValidationError
from app.normalization import normalize_name
from app.schemas.admission import KnowledgeCandidatePatchInput
from app.services.knowledge_candidates import (
    KnowledgeCandidateService,
)
from app.services.knowledge_integration import (
    KnowledgeIntegrationWriter,
)

DOMAIN_ID = "dom_kc"
ANCHOR_ID = "ent_kc_anchor"


async def _seed_domain(session_factory) -> None:
    async with session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Knowledge Candidates",
                description="候选知识测试。",
                is_active=True,
            )
        )
        await session.flush()
        session.add(
            Entity(
                id="ent_kc_root",
                domain_id=DOMAIN_ID,
                name="Knowledge Candidates",
                normalized_name=normalize_name(
                    "Knowledge Candidates"
                ),
                aliases_json="[]",
                entity_type="CONCEPT",
                is_root=True,
                is_orphan=False,
                status="VERIFIED",
            )
        )
        await session.flush()
        session.add(
            Entity(
                id=ANCHOR_ID,
                domain_id=DOMAIN_ID,
                name="Reinforcement Learning",
                normalized_name=normalize_name(
                    "Reinforcement Learning"
                ),
                aliases_json="[]",
                entity_type="CONCEPT",
                is_orphan=False,
                status="VERIFIED",
            )
        )
        await session.commit()


async def _add_pending_entity(
    session_factory,
    *,
    entity_id: str,
    name: str,
    entity_type: str = "TECHNIQUE",
) -> None:
    async with session_factory() as session:
        session.add(
            Entity(
                id=entity_id,
                domain_id=DOMAIN_ID,
                name=name,
                normalized_name=normalize_name(name),
                aliases_json="[]",
                entity_type=entity_type,
                is_inferred=True,
                is_orphan=True,
                status="PENDING_ADMISSION",
            )
        )
        await session.commit()


async def _add_co_proposed_relation(
    session_factory,
    *,
    judgment_id: str = "pj_kc_co",
) -> None:
    async with session_factory() as session:
        session.add_all(
            [
                Entity(
                    id="ent_kc_co_source",
                    domain_id=DOMAIN_ID,
                    name="Graph Retrieval",
                    normalized_name=normalize_name(
                        "Graph Retrieval"
                    ),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_inferred=True,
                    is_orphan=True,
                    status="PENDING_ADMISSION",
                    judgment_id=judgment_id,
                ),
                Entity(
                    id="ent_kc_co_target",
                    domain_id=DOMAIN_ID,
                    name="Vector Index",
                    normalized_name=normalize_name(
                        "Vector Index"
                    ),
                    aliases_json="[]",
                    entity_type="TOOL",
                    is_inferred=True,
                    is_orphan=True,
                    status="PENDING_ADMISSION",
                    judgment_id=judgment_id,
                ),
            ]
        )
        await session.flush()
        session.add(
            Relation(
                id="rel_kc_co",
                domain_id=DOMAIN_ID,
                source_entity_id="ent_kc_co_source",
                target_entity_id="ent_kc_co_target",
                relation_type="USES",
                status="PENDING_ADMISSION",
                is_inferred=True,
                judgment_id=judgment_id,
            )
        )
        await session.commit()


def _preview(
    *,
    anchor_id: str = ANCHOR_ID,
    relation_type: str = "DEPENDS_ON",
) -> dict:
    return {
        "anchors": [
            {
                "id": anchor_id,
                "name": "Reinforcement Learning",
                "entity_type": "CONCEPT",
                "degree": 1,
                "is_root": False,
            }
        ],
        "proposed_nodes": [],
        "proposed_relations": [
            {
                "temp_id": "pr_1",
                "source_ref": "ITEM",
                "source_name": "GRPO",
                "target_ref": anchor_id,
                "target_name": "Reinforcement Learning",
                "relation_type": relation_type,
                "custom_label": None,
                "rationale": "GRPO 依赖策略优化。",
                "is_inferred": True,
            }
        ],
        "proposed_paths": [],
        "proposed_replacements": [],
        "scope": {"max_hops": 2},
        "model_mode": "LLM_INFERRED",
        "warnings": [],
        "generated_at": "2026-12-11T00:00:00Z",
    }


@pytest.fixture
async def session_factory(tmp_path: Path):
    engine = create_engine(tmp_path / "knowledge.db")
    await init_models(engine)
    factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    await _seed_domain(factory)
    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_list_lazily_creates_integration_rows(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    service = KnowledgeCandidateService(session_factory)
    data = await service.list(domain_id=DOMAIN_ID)
    assert data["counts"]["entities"] == 1
    item = data["items"][0]
    assert item["status"] == "PENDING_CONFIRMATION"
    assert item["trust"] == "INFERRED"
    assert item["integration"]["status"] == "NOT_STARTED"
    async with session_factory() as session:
        integration = await session.get(
            KnowledgeIntegration, "ent_kc_grpo"
        )
        assert integration is not None
        assert integration.status == "NOT_STARTED"


@pytest.mark.asyncio
async def test_patch_basic_fields_marks_reintegrating(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    service = KnowledgeCandidateService(session_factory)
    item = await service.patch(
        "ENTITY",
        "ent_kc_grpo",
        KnowledgeCandidatePatchInput(name="Group Relative Policy"),
    )
    assert item["name"] == "Group Relative Policy"
    assert item["integration"]["status"] == "REINTEGRATING"
    async with session_factory() as session:
        entity = await session.get(Entity, "ent_kc_grpo")
        assert entity is not None
        assert entity.normalized_name == normalize_name(
            "Group Relative Policy"
        )


@pytest.mark.asyncio
async def test_patch_aliases_does_not_reintegrate(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    service = KnowledgeCandidateService(session_factory)
    item = await service.patch(
        "ENTITY",
        "ent_kc_grpo",
        KnowledgeCandidatePatchInput(aliases=["Group Relative"]),
    )
    assert item["aliases"] == ["Group Relative"]
    assert item["integration"]["status"] == "NOT_STARTED"


@pytest.mark.asyncio
async def test_accept_applies_ready_preview_and_writes_graph(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    async with session_factory() as session:
        session.add(
            KnowledgeIntegration(
                item_id="ent_kc_grpo",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                status="READY",
                preview_json=json.dumps(_preview()),
                generated_preview_json=json.dumps(_preview()),
            )
        )
        await session.commit()

    bridge_calls: list[list[str]] = []
    relink_calls: list[list[str]] = []

    async def bridge(domain_id: str, entity_ids: list[str]):
        bridge_calls.append(list(entity_ids))
        return {"job_id": "job_bridge", "entity_count": 0}

    async def relink(
        domain_id: str, *, entity_ids=None, **_kwargs
    ):
        relink_calls.append(list(entity_ids or []))
        return {"job_id": "job_relink"}

    writer = KnowledgeIntegrationWriter(
        session_factory,
        bridge_enqueuer=bridge,
        relink_enqueuer=relink,
    )
    service = KnowledgeCandidateService(
        session_factory, writer=writer
    )
    result = await service.accept(
        DOMAIN_ID,
        entity_ids=["ent_kc_grpo"],
        relation_ids=[],
    )
    assert result["accepted_entity_ids"] == ["ent_kc_grpo"]
    assert result["created_relation_ids"]

    async with session_factory() as session:
        entity = await session.get(Entity, "ent_kc_grpo")
        assert entity is not None
        assert entity.status == "VERIFIED"
        relation = (
            await session.execute(
                select(Relation).where(
                    Relation.source_entity_id == "ent_kc_grpo"
                )
            )
        ).scalars().first()
        assert relation is not None
        assert relation.status == "VERIFIED"
        assert relation.is_inferred is True
        assert relation.proposed_by == "ATLAS_BRIDGE"
        integration = await session.get(
            KnowledgeIntegration, "ent_kc_grpo"
        )
        assert integration is not None
        assert integration.status == "ACCEPTED"
    assert bridge_calls == [["ent_kc_grpo"]]
    assert len(relink_calls) == 1
    assert set(relink_calls[0]) == {
        "ent_kc_grpo",
        ANCHOR_ID,
    }


@pytest.mark.asyncio
async def test_preview_edit_prunes_edges_for_removed_node(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    preview = _preview()
    preview["proposed_nodes"] = [
        {
            "temp_id": "pn_1",
            "name": "Policy Optimization",
            "entity_type": "CONCEPT",
            "rationale": "中间节点。",
            "is_inferred": True,
        }
    ]
    preview["proposed_relations"] = [
        {
            "temp_id": "pr_1",
            "source_ref": "ITEM",
            "source_name": "GRPO",
            "target_ref": "pn_1",
            "target_name": "Policy Optimization",
            "relation_type": "DEPENDS_ON",
            "rationale": "依赖中间节点。",
            "is_inferred": True,
        }
    ]
    async with session_factory() as session:
        session.add(
            KnowledgeIntegration(
                item_id="ent_kc_grpo",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                status="READY",
                preview_json=json.dumps(preview),
            )
        )
        await session.commit()

    edited = dict(preview)
    edited["proposed_nodes"] = []
    service = KnowledgeCandidateService(session_factory)
    item = await service.patch(
        "ENTITY",
        "ent_kc_grpo",
        KnowledgeCandidatePatchInput(
            integration_preview=edited
        ),
    )
    stored = item["integration"]["preview"]
    assert stored["proposed_nodes"] == []
    assert stored["proposed_relations"] == []
    assert any(
        "一并删除" in warning
        for warning in stored["warnings"]
    )


@pytest.mark.asyncio
async def test_accept_with_empty_selection_keeps_graph_unchanged(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    async with session_factory() as session:
        session.add(
            KnowledgeIntegration(
                item_id="ent_kc_grpo",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                status="READY",
                preview_json=json.dumps(_preview()),
            )
        )
        await session.commit()

    service = KnowledgeCandidateService(session_factory)
    result = await service.accept(
        DOMAIN_ID,
        entity_ids=["ent_kc_grpo"],
        relation_ids=[],
        decisions=[
            {
                "item_type": "ENTITY",
                "item_id": "ent_kc_grpo",
                "mode": "INTEGRATE",
                "accepted_proposal_ids": [],
            }
        ],
    )
    assert result["created_relation_ids"] == []
    async with session_factory() as session:
        entity = await session.get(Entity, "ent_kc_grpo")
        assert entity is not None
        assert entity.status == "VERIFIED"
        count = int(
            await session.scalar(
                select(func.count()).select_from(Relation)
            )
            or 0
        )
        assert count == 0


@pytest.mark.asyncio
async def test_accept_invalid_preview_rolls_back_candidate(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    preview = _preview(anchor_id="ent_missing")
    async with session_factory() as session:
        session.add(
            KnowledgeIntegration(
                item_id="ent_kc_grpo",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                status="READY",
                preview_json=json.dumps(preview),
            )
        )
        await session.commit()

    service = KnowledgeCandidateService(session_factory)
    with pytest.raises(ValidationError):
        await service.accept(
            DOMAIN_ID,
            entity_ids=["ent_kc_grpo"],
            relation_ids=[],
        )
    async with session_factory() as session:
        entity = await session.get(Entity, "ent_kc_grpo")
        assert entity is not None
        assert entity.status == "PENDING_ADMISSION"


@pytest.mark.asyncio
async def test_set_orphan_only_skips_preview(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    async with session_factory() as session:
        session.add(
            KnowledgeIntegration(
                item_id="ent_kc_grpo",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                status="READY",
                preview_json=json.dumps(_preview()),
            )
        )
        await session.commit()

    service = KnowledgeCandidateService(session_factory)
    item = await service.set_orphan_only(
        "ENTITY", "ent_kc_grpo"
    )
    assert item["integration"]["preview"]["mode"] == "ORPHAN_ONLY"
    result = await service.accept(
        DOMAIN_ID,
        entity_ids=["ent_kc_grpo"],
        relation_ids=[],
    )
    assert result["created_relation_ids"] == []
    async with session_factory() as session:
        entity = await session.get(Entity, "ent_kc_grpo")
        assert entity is not None
        assert entity.status == "VERIFIED"
        integration = await session.get(
            KnowledgeIntegration, "ent_kc_grpo"
        )
        assert integration is not None
        assert integration.status == "ACCEPTED"


@pytest.mark.asyncio
async def test_reject_hard_deletes_candidate_evidence_and_jobs(
    session_factory,
) -> None:
    await _add_pending_entity(
        session_factory, entity_id="ent_kc_grpo", name="GRPO"
    )
    async with session_factory() as session:
        session.add(
            Relation(
                id="rel_kc_pending",
                domain_id=DOMAIN_ID,
                source_entity_id="ent_kc_grpo",
                target_entity_id=ANCHOR_ID,
                relation_type="DEPENDS_ON",
                status="PENDING_ADMISSION",
            )
        )
        session.add(
            ProposalJudgment(
                id="pj_kc",
                proposal_kind="ENTITY",
                origin="CONVERSATION",
                trust_mode="DECLARED",
                normalized_key="grpo",
                proposed_name="GRPO",
                payload_json="{}",
                status="ACCEPTED",
                pending_item_id="ent_kc_grpo",
            )
        )
        session.add(
            KnowledgeIntegration(
                item_id="ent_kc_grpo",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                status="RUNNING",
            )
        )
        await session.flush()
        session.add(
            BackgroundJob(
                id="job_kc",
                job_type="KNOWLEDGE_INTEGRATION",
                status="PENDING",
                domain_id=DOMAIN_ID,
                pending_item_id="ent_kc_grpo",
                trigger_source="SYSTEM",
                input_json="{}",
            )
        )
        await session.commit()

    service = KnowledgeCandidateService(session_factory)
    result = await service.reject(
        DOMAIN_ID,
        entity_ids=["ent_kc_grpo"],
        relation_ids=[],
    )
    assert result["rejected_entity_ids"] == ["ent_kc_grpo"]
    assert result["rejected_relation_ids"] == ["rel_kc_pending"]
    async with session_factory() as session:
        assert await session.get(Entity, "ent_kc_grpo") is None
        assert await session.get(Relation, "rel_kc_pending") is None
        assert (
            await session.get(KnowledgeIntegration, "ent_kc_grpo")
            is None
        )
        assert await session.get(ProposalJudgment, "pj_kc") is None
        assert await session.get(BackgroundJob, "job_kc") is None


@pytest.mark.asyncio
async def test_accept_relation_groups_co_proposed_endpoints(
    session_factory,
) -> None:
    await _add_co_proposed_relation(session_factory)
    service = KnowledgeCandidateService(session_factory)
    result = await service.accept(
        DOMAIN_ID,
        entity_ids=[],
        relation_ids=["rel_kc_co"],
    )
    assert result["accepted_relation_ids"] == ["rel_kc_co"]
    assert set(result["co_proposed_entity_ids"]) == {
        "ent_kc_co_source",
        "ent_kc_co_target",
    }
    assert set(result["accepted_entity_ids"]) == {
        "ent_kc_co_source",
        "ent_kc_co_target",
    }
    async with session_factory() as session:
        relation = await session.get(Relation, "rel_kc_co")
        assert relation is not None
        assert relation.status == "VERIFIED"
        for entity_id in (
            "ent_kc_co_source",
            "ent_kc_co_target",
        ):
            entity = await session.get(Entity, entity_id)
            assert entity is not None
            assert entity.status == "VERIFIED"


@pytest.mark.asyncio
async def test_reject_relation_cascades_co_proposed_endpoints(
    session_factory,
) -> None:
    await _add_co_proposed_relation(session_factory)
    service = KnowledgeCandidateService(session_factory)
    result = await service.reject(
        DOMAIN_ID,
        entity_ids=[],
        relation_ids=["rel_kc_co"],
    )
    assert result["rejected_relation_ids"] == ["rel_kc_co"]
    assert set(result["rejected_entity_ids"]) == {
        "ent_kc_co_source",
        "ent_kc_co_target",
    }
    async with session_factory() as session:
        assert await session.get(Relation, "rel_kc_co") is None
        assert (
            await session.get(Entity, "ent_kc_co_source") is None
        )
        assert (
            await session.get(Entity, "ent_kc_co_target") is None
        )
