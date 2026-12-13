from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select

from app.db.models import BackgroundJob, Entity, Relation, SeedDomain

DOMAIN_ID = "dom_direct_edit"


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id=DOMAIN_ID, name="Direct Edit Domain")
        )
        await session.flush()
        session.add_all(
            [
                Entity(
                    id="ent_root_direct",
                    domain_id=DOMAIN_ID,
                    name="Direct Edit Domain",
                    normalized_name="directeditdomain",
                    entity_type="CONCEPT",
                    is_root=True,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_direct_a",
                    domain_id=DOMAIN_ID,
                    name="Alpha",
                    normalized_name="alpha",
                    entity_type="TECHNIQUE",
                    proposed_by="EXTRACTION",
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_direct_b",
                    domain_id=DOMAIN_ID,
                    name="Beta",
                    normalized_name="beta",
                    entity_type="TOOL",
                    proposed_by="USER_DIALOGUE",
                    is_inferred=True,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_direct_c",
                    domain_id=DOMAIN_ID,
                    name="Gamma",
                    normalized_name="gamma",
                    entity_type="APPLICATION",
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Relation(
                    id="rel_direct_ab",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_direct_a",
                    target_entity_id="ent_direct_b",
                    relation_type="DEPENDS_ON",
                    is_inferred=True,
                    proposed_by="ATLAS_BRIDGE",
                    status="VERIFIED",
                ),
                Relation(
                    id="rel_direct_superseded",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_direct_a",
                    target_entity_id="ent_direct_c",
                    relation_type="APPLIES_TO",
                    is_inferred=True,
                    proposed_by="ATLAS_BRIDGE",
                    status="VERIFIED",
                    superseded_by_relation_id="rel_direct_ab",
                    superseded_at=datetime(2026, 1, 2, 3, 4, 5),
                ),
            ]
        )
        session.add(
            Relation(
                id="rel_direct_root",
                domain_id=DOMAIN_ID,
                source_entity_id="ent_direct_a",
                target_entity_id="ent_root_direct",
                relation_type="IN_DOMAIN",
                status="VERIFIED",
            )
        )
        await session.commit()


async def test_patch_entity_marks_user_direct(client, app) -> None:
    await _seed(app)
    detail = await client.get(
        "/api/v1/entities/ent_direct_a/detail"
    )
    updated_at = detail.json()["data"]["entity"]["updated_at"]

    response = await client.patch(
        "/api/v1/entities/ent_direct_a",
        json={
            "name": "Alpha 2",
            "aliases": ["Alpha Prime"],
            "custom_label": None,
            "expected_updated_at": updated_at,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["target_type"] == "ENTITY"
    assert {change["field"] for change in data["changes"]} == {
        "name",
        "aliases",
    }

    async with app.state.session_factory() as session:
        entity = await session.get(Entity, "ent_direct_a")
        assert entity is not None
        assert entity.name == "Alpha 2"
        assert entity.normalized_name == "alpha2"
        assert json.loads(entity.aliases_json) == ["Alpha Prime"]
        assert entity.proposed_by == "USER_DIRECT"


async def test_patch_relation_marks_user_direct_and_relinks(
    client, app
) -> None:
    await _seed(app)
    detail = await client.get(
        "/api/v1/relations/rel_direct_ab/detail"
    )
    updated_at = detail.json()["data"]["relation"]["updated_at"]

    response = await client.patch(
        "/api/v1/relations/rel_direct_ab",
        json={
            "relation_type": "COMBINES_WITH",
            "expected_updated_at": updated_at,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["target_type"] == "RELATION"

    async with app.state.session_factory() as session:
        relation = await session.get(Relation, "rel_direct_ab")
        assert relation is not None
        assert relation.relation_type == "COMBINES_WITH"
        assert relation.proposed_by == "USER_DIRECT"
        jobs = (
            (
                await session.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.domain_id == DOMAIN_ID,
                        BackgroundJob.job_type == "GRAPH_BRIDGE",
                    )
                )
            )
            .scalars()
            .all()
        )
    relink = [
        job
        for job in jobs
        if json.loads(job.input_json).get("mode") == "RELINK"
    ]
    assert relink
    payload = json.loads(relink[-1].input_json)
    assert payload["scope"] == "NEIGHBORHOOD"
    assert set(payload["entity_ids"]) == {
        "ent_direct_a",
        "ent_direct_b",
    }


async def test_patch_rejects_stale_timestamp(client, app) -> None:
    await _seed(app)
    response = await client.patch(
        "/api/v1/entities/ent_direct_a",
        json={
            "name": "Stale Write",
            "expected_updated_at": "2000-01-01T00:00:00Z",
        },
    )
    assert response.status_code == 409
    assert response.json()["message"] == "图谱内容已变化，请刷新详情后重试。"


async def test_patch_rejects_root_entity_and_root_relation(
    client, app
) -> None:
    await _seed(app)
    root_response = await client.patch(
        "/api/v1/entities/ent_root_direct",
        json={"name": "Renamed Root"},
    )
    assert root_response.status_code == 422
    assert "领域根节点" in root_response.json()["message"]

    relation_response = await client.patch(
        "/api/v1/relations/rel_direct_root",
        json={"relation_type": "DEPENDS_ON"},
    )
    assert relation_response.status_code == 422
    assert "领域根节点" in relation_response.json()["message"]


async def test_patch_rejects_superseded_relation(client, app) -> None:
    await _seed(app)
    response = await client.patch(
        "/api/v1/relations/rel_direct_superseded",
        json={"relation_type": "COMBINES_WITH"},
    )
    assert response.status_code == 422
    assert "已替代" in response.json()["message"]
