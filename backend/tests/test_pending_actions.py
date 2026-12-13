from __future__ import annotations

import json

from app.db.models import AtlasAction, AtlasSession


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add_all(
            [
                AtlasSession(id="sess_a", title="Session A"),
                AtlasSession(id="sess_b", title="Session B"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                AtlasAction(
                    id="act_intel",
                    session_id="sess_a",
                    action_type="INTEL_SUBMISSION",
                    status="AWAITING_CONFIRMATION",
                    input_json="{}",
                    result_json=json.dumps(
                        {"summary": "投喂校验待确认"}
                    ),
                ),
                AtlasAction(
                    id="act_graph",
                    session_id="sess_a",
                    action_type="GRAPH_EDIT",
                    status="AWAITING_CONFIRMATION",
                    input_json="{}",
                    result_json=json.dumps(
                        {"summary": "图谱新建待确认"}
                    ),
                ),
                AtlasAction(
                    id="act_done",
                    session_id="sess_b",
                    action_type="INTEL_SUBMISSION",
                    status="COMPLETED",
                    input_json="{}",
                    result_json=json.dumps(
                        {"summary": "已完成"}
                    ),
                ),
            ]
        )
        await session.commit()


async def test_pending_actions_aggregate_across_sessions(
    client, app
) -> None:
    await _seed(app)

    response = await client.get(
        "/api/v1/atlas/actions/pending"
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 2
    assert {item["action_id"] for item in data["items"]} == {
        "act_intel",
        "act_graph",
    }
    by_id = {item["action_id"]: item for item in data["items"]}
    assert by_id["act_intel"]["session_title"] == "Session A"
    assert by_id["act_intel"]["summary"] == "投喂校验待确认"
    assert by_id["act_graph"]["session_title"] == "Session A"
    assert all(
        item["status"] == "AWAITING_CONFIRMATION"
        for item in data["items"]
    )

    limited = await client.get(
        "/api/v1/atlas/actions/pending",
        params={"limit": 1},
    )
    limited_data = limited.json()["data"]
    assert len(limited_data["items"]) == 1
    assert limited_data["total"] == 2


async def test_pending_route_does_not_shadow_action_detail(
    client, app
) -> None:
    await _seed(app)
    response = await client.get(
        "/api/v1/atlas/actions/act_intel"
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["action_id"] == "act_intel"


async def test_pending_actions_drop_with_session_delete(
    client, app
) -> None:
    await _seed(app)
    deleted = await client.delete(
        "/api/v1/atlas/sessions/sess_a"
    )
    assert deleted.status_code == 200, deleted.text
    response = await client.get(
        "/api/v1/atlas/actions/pending"
    )
    data = response.json()["data"]
    assert data["total"] == 0
    assert data["items"] == []
