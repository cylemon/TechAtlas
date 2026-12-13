from __future__ import annotations

import json

import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from app.db.models import (
    AtlasAction,
    AtlasSession,
    Entity,
    Relation,
    SeedDomain,
)

DOMAIN_ID = "dom_edit"
SESSION_ID = "sess_edit"


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Agent Systems",
                description="图谱排空测试。",
                is_active=True,
            )
        )
        await session.flush()
        session.add(AtlasSession(id=SESSION_ID, title="Edit"))
        session.add_all(
            [
                Entity(
                    id="ent_a",
                    domain_id=DOMAIN_ID,
                    name="Agent Memory",
                    normalized_name="agentmemory",
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_orphan=True,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_b",
                    domain_id=DOMAIN_ID,
                    name="Vector Store",
                    normalized_name="vectorstore",
                    aliases_json="[]",
                    entity_type="TECHNIQUE",
                    is_orphan=True,
                    status="VERIFIED",
                ),
            ]
        )
        await session.commit()


async def _seed_action(
    app,
    *,
    action_type: str = "GRAPH_EDIT",
    input_payload: dict | None = None,
    result_payload: dict | None = None,
    status: str = "AWAITING_CONFIRMATION",
) -> str:
    action_id = f"act_legacy_{action_type.lower()}"
    async with app.state.session_factory() as session:
        session.add(
            AtlasAction(
                id=action_id,
                session_id=SESSION_ID,
                action_type=action_type,
                status=status,
                input_json=json.dumps(
                    input_payload or {}, ensure_ascii=False
                ),
                result_json=json.dumps(
                    result_payload or {}, ensure_ascii=False
                ),
            )
        )
        await session.commit()
    return action_id


async def _execute(client, action_id: str, decision: str):
    return await client.post(
        f"/api/v1/atlas/actions/{action_id}/execute",
        json={"decision": decision},
    )


async def _count(app, model) -> int:
    async with app.state.session_factory() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(model)
            )
            or 0
        )


async def test_propose_graph_create_is_retired(
    running_app,
) -> None:
    app = running_app
    assert (
        app.state.capability_registry.get("propose_graph_create")
        is None
    )
    assert (
        app.state.capability_registry.get(
            "propose_intel_submission"
        )
        is None
    )
    assert (
        app.state.capability_registry.get(
            "execute_intel_submission"
        )
        is None
    )
    tool_names = {
        tool["function"]["name"]
        for tool in app.state.tool_registry.tool_schemas()
    }
    assert "propose_graph_create" not in tool_names
    assert "propose_intel_submission" not in tool_names


async def test_historical_entity_action_can_be_drained(
    client, running_app
) -> None:
    app = running_app
    await _seed(app)
    action_id = await _seed_action(
        app,
        input_payload={
            "operation": "UPSERT_ENTITY",
            "domain_id": DOMAIN_ID,
            "entity": {
                "name": "Episodic Buffer",
                "entity_type": "CONCEPT",
                "aliases": ["EB"],
            },
            "rationale": "历史图谱编辑动作。",
        },
    )
    response = await _execute(client, action_id, "CONFIRM")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "COMPLETED"
    assert data["result"]["applied"] is True

    async with app.state.session_factory() as session:
        entity = await session.scalar(
            select(Entity).where(
                Entity.domain_id == DOMAIN_ID,
                Entity.normalized_name == "episodicbuffer",
            )
        )
        action = await session.get(AtlasAction, action_id)
    assert entity is not None
    assert entity.status == "VERIFIED"
    assert entity.is_inferred is True
    assert entity.proposed_by == "USER_DIALOGUE"
    assert entity.aliases_json == '["EB"]'
    assert action is not None
    assert action.status == "COMPLETED"
    assert await _count(app, Relation) == 0


async def test_historical_relation_action_can_be_drained(
    client, running_app
) -> None:
    app = running_app
    await _seed(app)
    action_id = await _seed_action(
        app,
        input_payload={
            "operation": "UPSERT_RELATION",
            "domain_id": DOMAIN_ID,
            "relation": {
                "source_entity_id": "ent_a",
                "target_entity_id": "ent_b",
                "relation_type": "DEPENDS_ON",
            },
            "rationale": "历史图谱编辑动作。",
        },
    )
    response = await _execute(client, action_id, "CONFIRM")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "COMPLETED"
    assert data["result"]["applied"] is True

    async with app.state.session_factory() as session:
        relation = await session.scalar(
            select(Relation).where(
                Relation.source_entity_id == "ent_a",
                Relation.target_entity_id == "ent_b",
                Relation.relation_type == "DEPENDS_ON",
            )
        )
    assert relation is not None
    assert relation.status == "VERIFIED"
    assert relation.is_inferred is True


async def test_historical_action_can_be_cancelled(
    client, running_app
) -> None:
    app = running_app
    await _seed(app)
    action_id = await _seed_action(
        app,
        input_payload={
            "operation": "UPSERT_ENTITY",
            "domain_id": DOMAIN_ID,
            "entity": {
                "name": "Episodic Buffer",
                "entity_type": "CONCEPT",
            },
        },
    )
    response = await _execute(client, action_id, "CANCEL")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "CANCELLED"
    assert data["result"]["applied"] is False
    async with app.state.session_factory() as session:
        entity = await session.scalar(
            select(Entity).where(
                Entity.normalized_name == "episodicbuffer"
            )
        )
    assert entity is None


async def test_historical_preview_pending_blocks_confirmation(
    client, running_app
) -> None:
    app = running_app
    await _seed(app)
    action_id = await _seed_action(
        app,
        input_payload={
            "operation": "UPSERT_ENTITY",
            "domain_id": DOMAIN_ID,
            "entity": {
                "name": "Episodic Buffer",
                "entity_type": "CONCEPT",
            },
        },
        result_payload={
            "preview_status": "PENDING",
            "preview_output": None,
        },
    )
    response = await _execute(client, action_id, "CONFIRM")
    assert response.status_code == 422, response.text
    async with app.state.session_factory() as session:
        action = await session.get(AtlasAction, action_id)
    assert action is not None
    assert action.status == "AWAITING_CONFIRMATION"


async def test_retired_intel_action_cannot_be_executed(
    client, running_app
) -> None:
    app = running_app
    await _seed(app)
    action_id = await _seed_action(
        app,
        action_type="INTEL_SUBMISSION",
        input_payload={
            "text": "GRPO is an algorithm.",
            "active_domain_ids": [DOMAIN_ID],
        },
        result_payload={"decision_action": "HOLD_FOR_USER_CONFIRM"},
    )
    response = await _execute(client, action_id, "CONFIRM_INGEST")
    assert response.status_code == 422, response.text
    async with app.state.session_factory() as session:
        action = await session.get(AtlasAction, action_id)
    assert action is not None
    assert action.status == "AWAITING_CONFIRMATION"
