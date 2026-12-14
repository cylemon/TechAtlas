from __future__ import annotations

from app.db.models import SeedDomain

DOMAIN_ID = "dom_positions"
MISSING_DOMAIN_ID = "dom_positions_missing"


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Positions Domain",
                description="图谱节点位置持久化测试领域。",
            )
        )
        await session.commit()


async def test_graph_positions_round_trip(client, app) -> None:
    await _seed(app)

    response = await client.get(
        "/api/v1/graph/positions",
        params={"domain_id": DOMAIN_ID},
    )
    assert response.status_code == 200, response.text
    empty = response.json()["data"]
    assert empty["positions"] == {}
    assert empty["updated_at"] is None

    positions = {
        "ent_graph_grpo": {"x": 12.5, "y": -34},
        "ent_graph_r1": {"x": 0, "y": 0},
    }
    response = await client.put(
        "/api/v1/graph/positions",
        json={"domain_id": DOMAIN_ID, "positions": positions},
    )
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert saved["domain_id"] == DOMAIN_ID
    assert saved["positions"] == {
        "ent_graph_grpo": {"x": 12.5, "y": -34.0},
        "ent_graph_r1": {"x": 0.0, "y": 0.0},
    }
    assert saved["updated_at"]

    response = await client.get(
        "/api/v1/graph/positions",
        params={"domain_id": DOMAIN_ID},
    )
    assert response.status_code == 200, response.text
    loaded = response.json()["data"]
    assert loaded["positions"] == saved["positions"]
    assert loaded["updated_at"] == saved["updated_at"]


async def test_graph_positions_replace_snapshot(client, app) -> None:
    await _seed(app)

    response = await client.put(
        "/api/v1/graph/positions",
        json={
            "domain_id": DOMAIN_ID,
            "positions": {
                "ent_a": {"x": 1, "y": 2},
                "ent_b": {"x": 3, "y": 4},
            },
        },
    )
    assert response.status_code == 200, response.text

    response = await client.put(
        "/api/v1/graph/positions",
        json={
            "domain_id": DOMAIN_ID,
            "positions": {"ent_a": {"x": 9, "y": 8}},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["positions"] == {
        "ent_a": {"x": 9.0, "y": 8.0}
    }

    response = await client.get(
        "/api/v1/graph/positions",
        params={"domain_id": DOMAIN_ID},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["positions"] == {
        "ent_a": {"x": 9.0, "y": 8.0}
    }


async def test_graph_positions_unknown_domain(client) -> None:
    response = await client.get(
        "/api/v1/graph/positions",
        params={"domain_id": MISSING_DOMAIN_ID},
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40403

    response = await client.put(
        "/api/v1/graph/positions",
        json={
            "domain_id": MISSING_DOMAIN_ID,
            "positions": {"ent_a": {"x": 1, "y": 2}},
        },
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40403


async def test_graph_positions_reject_invalid_payloads(
    client, app
) -> None:
    await _seed(app)

    for payload in (
        {
            "domain_id": DOMAIN_ID,
            "positions": {"ent_a": {"x": "bad", "y": 2}},
        },
        {
            "domain_id": DOMAIN_ID,
            "positions": {"ent_a": {"x": 2_000_000, "y": 2}},
        },
        {
            "domain_id": "",
            "positions": {"ent_a": {"x": 1, "y": 2}},
        },
    ):
        response = await client.put(
            "/api/v1/graph/positions", json=payload
        )
        assert response.status_code == 422, response.text
        assert response.json()["code"] == 42200
