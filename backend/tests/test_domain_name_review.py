from __future__ import annotations

import json

from sqlalchemy import select

from app.db.models import Entity, SeedDomain


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add_all(
            [
                SeedDomain(
                    id="dom_review",
                    name="Agent Systems",
                    description="智能体系统与记忆。",
                    keywords_json=json.dumps(["agent", "memory"]),
                    is_active=True,
                ),
                SeedDomain(
                    id="dom_other",
                    name="AI Agent",
                    description="智能体方向。",
                    is_active=True,
                ),
            ]
        )
        await session.flush()
        session.add(
            Entity(
                id="ent_review_root",
                domain_id="dom_review",
                name="Agent Systems",
                normalized_name="agentsystems",
                entity_type="CONCEPT",
                is_root=True,
                status="VERIFIED",
            )
        )
        session.add(
            Entity(
                id="ent_review_existing",
                domain_id="dom_review",
                name="Memory Runtime",
                normalized_name="memoryruntime",
                entity_type="CONCEPT",
                status="VERIFIED",
            )
        )
        await session.commit()


async def test_name_review_rejects_duplicate_name(client, app) -> None:
    await _seed(app)
    response = await client.post(
        "/api/v1/domains/dom_review/name-review",
        json={"name": "AI Agent"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["verdict"] == "UNSUITABLE"
    assert data["deterministic"]["valid"] is False
    assert data["deterministic"]["unique"] is False
    assert data["deterministic"]["conflicts"][0]["domain_id"] == (
        "dom_other"
    )
    assert data["assessment"] is None


async def test_name_review_rejects_same_domain_entity_name(
    client, app
) -> None:
    await _seed(app)
    response = await client.post(
        "/api/v1/domains/dom_review/name-review",
        json={"name": "Memory Runtime"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["verdict"] == "UNSUITABLE"
    assert any(
        "同领域已存在同名实体" in error
        for error in data["deterministic"]["errors"]
    )


async def test_name_review_no_change_skips_model(client, app) -> None:
    await _seed(app)
    response = await client.post(
        "/api/v1/domains/dom_review/name-review",
        json={"name": "Agent Systems"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["changed"] is False
    assert data["verdict"] == "SUITABLE"
    assert data["assessment"] is None


async def test_name_review_degrades_without_model(client, app) -> None:
    await _seed(app)
    response = await client.post(
        "/api/v1/domains/dom_review/name-review",
        json={"name": "Agent Runtime Memory"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["deterministic"]["valid"] is True
    assert data["assessment"] is None
    assert data["degraded"] is True


async def test_name_review_returns_model_assessment(
    client, app, monkeypatch
) -> None:
    await _seed(app)

    class FakeReviewRouter:
        async def chat_with_tools(self, **_kwargs):
            return {
                "content": json.dumps(
                    {
                        "verdict": "NEEDS_ADJUSTMENT",
                        "fit": "TOO_BROAD",
                        "overlap_notes": "与 AI Agent 有重叠。",
                        "marketing_risk": "",
                        "suggestions": [
                            "Agent Memory Runtime"
                        ],
                        "summary": "范围偏宽，建议聚焦记忆运行时。",
                    },
                    ensure_ascii=False,
                ),
                "tool_calls": [],
            }

    service = app.state.domain_name_review_service
    monkeypatch.setattr(
        service, "_provider_router", FakeReviewRouter()
    )
    response = await client.post(
        "/api/v1/domains/dom_review/name-review",
        json={"name": "Agent Runtime"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["verdict"] == "NEEDS_ADJUSTMENT"
    assert data["assessment"]["fit"] == "TOO_BROAD"
    assert data["assessment"]["suggestions"] == [
        "Agent Memory Runtime"
    ]
    assert data["degraded"] is False


async def test_name_review_does_not_write_domain(
    client, app
) -> None:
    await _seed(app)
    response = await client.post(
        "/api/v1/domains/dom_review/name-review",
        json={"name": "Agent Runtime"},
    )
    assert response.status_code == 200, response.text
    async with app.state.session_factory() as session:
        domain = await session.scalar(
            select(SeedDomain).where(
                SeedDomain.id == "dom_review"
            )
        )
    assert domain is not None
    assert domain.name == "Agent Systems"
