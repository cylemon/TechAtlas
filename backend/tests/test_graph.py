from __future__ import annotations

from datetime import datetime

from app.db.models import (
    Entity,
    EvidenceLink,
    Relation,
    SeedDomain,
    Source,
)

DOMAIN_ID = "dom_graph"
EMPTY_DOMAIN_ID = "dom_empty"


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Graph Domain",
                description="图谱读取测试领域。",
            )
        )
        session.add(
            SeedDomain(id=EMPTY_DOMAIN_ID, name="Empty Domain")
        )
        session.add(
            Source(
                id="src_graph_a",
                source_kind="ARXIV",
                external_id="2601.11111",
                title="Graph extraction source A",
                url="https://arxiv.org/abs/2601.11111",
                published_at=datetime(2026, 1, 2, 3, 4, 5),
                raw_content_hash="hash-graph-a",
                raw_excerpt="GRPO was evaluated on MATH-500.",
            )
        )
        session.add(
            Source(
                id="src_graph_b",
                source_kind="RSS_ATOM",
                title="Graph source B",
                url="https://example.com/b",
                raw_content_hash="hash-graph-b",
                raw_excerpt="DeepSeek-R1 combines reasoning with tree search.",
            )
        )
        await session.flush()

        session.add_all(
            [
                Entity(
                    id="ent_graph_grpo",
                    domain_id=DOMAIN_ID,
                    name="GRPO",
                    normalized_name="grpo",
                    aliases_json='["Group Relative Policy Optimization"]',
                    entity_type="TECHNIQUE",
                    confidence_score=0.94,
                    self_consistency=0.96,
                    evidence_grounding=0.93,
                    ontology_alignment=1.0,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_graph_r1",
                    domain_id=DOMAIN_ID,
                    name="DeepSeek-R1",
                    normalized_name="deepseekr1",
                    entity_type="APPLICATION",
                    confidence_score=0.98,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_graph_math",
                    domain_id=DOMAIN_ID,
                    name="MATH-500",
                    normalized_name="math500",
                    entity_type="BENCHMARK",
                    confidence_score=0.96,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_graph_inferred",
                    domain_id=DOMAIN_ID,
                    name="Tree Search Bridge",
                    normalized_name="treesearchbridge",
                    entity_type="CONCEPT",
                    is_inferred=True,
                    inference_rationale="系统推断的桥梁节点。",
                    is_orphan=True,
                    confidence_score=0.7,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_graph_custom",
                    domain_id=DOMAIN_ID,
                    name="DSA 加速单元",
                    normalized_name="dsa加速单元",
                    entity_type="CUSTOM_ENTITY",
                    is_custom=True,
                    custom_label="专用算力芯片",
                    custom_definition="面向矩阵计算的专用加速硬件。",
                    is_orphan=True,
                    confidence_score=0.88,
                    status="VERIFIED",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Relation(
                    id="rel_graph_fact",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_graph_grpo",
                    target_entity_id="ent_graph_math",
                    relation_type="EVALUATED_ON",
                    confidence_score=0.95,
                    status="VERIFIED",
                ),
                Relation(
                    id="rel_graph_inferred",
                    domain_id=DOMAIN_ID,
                    source_entity_id="ent_graph_r1",
                    target_entity_id="ent_graph_grpo",
                    relation_type="COMBINES_WITH",
                    is_inferred=True,
                    inference_rationale="依据文献交叉检索推断。",
                    confidence_score=0.86,
                    status="VERIFIED",
                ),
            ]
        )
        session.add_all(
            [
                EvidenceLink(
                    id="link_graph_grpo",
                    target_type="ENTITY",
                    target_id="ent_graph_grpo",
                    source_id="src_graph_a",
                    evidence_quote="GRPO was evaluated on MATH-500.",
                ),
                EvidenceLink(
                    id="link_graph_math",
                    target_type="ENTITY",
                    target_id="ent_graph_math",
                    source_id="src_graph_a",
                    evidence_quote="GRPO was evaluated on MATH-500.",
                ),
                EvidenceLink(
                    id="link_graph_rel",
                    target_type="RELATION",
                    target_id="rel_graph_fact",
                    source_id="src_graph_a",
                    evidence_quote="GRPO was evaluated on MATH-500.",
                ),
            ]
        )
        await session.commit()


async def test_graph_projection_and_domain_selector(client, app) -> None:
    await _seed(app)
    response = await client.get(
        "/api/v1/graph", params={"domain_id": DOMAIN_ID}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert data["domain_id"] == DOMAIN_ID
    assert data["domain_name"] == "Graph Domain"
    assert data["domains"] == [
        {
            "id": DOMAIN_ID,
            "name": "Graph Domain",
            "entity_count": 5,
        }
    ]
    assert {node["id"] for node in data["nodes"]} == {
        "ent_graph_grpo",
        "ent_graph_r1",
        "ent_graph_math",
        "ent_graph_inferred",
        "ent_graph_custom",
    }
    assert {edge["id"] for edge in data["edges"]} == {
        "rel_graph_fact",
        "rel_graph_inferred",
    }
    assert data["orphan_count"] == 2
    assert data["legend"]["entity_types"][0] == {
        "key": "CONCEPT",
        "label": "核心概念",
    }

    by_id = {node["id"]: node for node in data["nodes"]}
    assert by_id["ent_graph_grpo"]["degree"] == 2
    assert by_id["ent_graph_grpo"]["aliases"] == [
        "Group Relative Policy Optimization"
    ]
    edge_by_id = {edge["id"]: edge for edge in data["edges"]}
    assert edge_by_id["rel_graph_inferred"]["is_inferred"] is True
    assert edge_by_id["rel_graph_inferred"][
        "inference_rationale"
    ]


async def test_graph_without_domain_uses_first_entity_domain(
    client, app
) -> None:
    await _seed(app)
    response = await client.get("/api/v1/graph")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["domain_id"] == DOMAIN_ID


async def test_graph_can_include_superseded_edges(client, app) -> None:
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            Relation(
                id="rel_graph_superseded",
                domain_id=DOMAIN_ID,
                source_entity_id="ent_graph_r1",
                target_entity_id="ent_graph_math",
                relation_type="APPLIES_TO",
                is_inferred=True,
                proposed_by="ATLAS_BRIDGE",
                confidence_score=0.4,
                status="VERIFIED",
                superseded_by_relation_id="rel_graph_inferred",
                superseded_at=datetime(2026, 1, 3, 0, 0, 0),
            )
        )
        await session.commit()

    default_response = await client.get(
        "/api/v1/graph", params={"domain_id": DOMAIN_ID}
    )
    assert default_response.status_code == 200
    default_data = default_response.json()["data"]
    assert "rel_graph_superseded" not in {
        edge["id"] for edge in default_data["edges"]
    }
    assert default_data["superseded_edge_count"] == 1

    response = await client.get(
        "/api/v1/graph",
        params={
            "domain_id": DOMAIN_ID,
            "include_superseded": "true",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "rel_graph_superseded" in {
        edge["id"] for edge in data["edges"]
    }
    assert data["superseded_edge_count"] == 1


async def test_graph_filters(client, app) -> None:
    await _seed(app)

    response = await client.get(
        "/api/v1/graph",
        params={"domain_id": DOMAIN_ID, "include_inferred": False},
    )
    data = response.json()["data"]
    assert "ent_graph_inferred" not in {
        node["id"] for node in data["nodes"]
    }
    assert "rel_graph_inferred" not in {
        edge["id"] for edge in data["edges"]
    }
    assert data["orphan_count"] == 1

    response = await client.get(
        "/api/v1/graph",
        params={"domain_id": DOMAIN_ID, "entity_type": "TECHNIQUE"},
    )
    data = response.json()["data"]
    assert [node["id"] for node in data["nodes"]] == [
        "ent_graph_grpo"
    ]
    assert data["edges"] == []

    response = await client.get(
        "/api/v1/graph",
        params={
            "domain_id": DOMAIN_ID,
            "relation_type": "EVALUATED_ON",
        },
    )
    data = response.json()["data"]
    assert [edge["id"] for edge in data["edges"]] == [
        "rel_graph_fact"
    ]

    response = await client.get(
        "/api/v1/graph",
        params={
            "domain_id": DOMAIN_ID,
            "evidence_source_id": "src_graph_a",
        },
    )
    data = response.json()["data"]
    assert {node["id"] for node in data["nodes"]} == {
        "ent_graph_grpo",
        "ent_graph_math",
    }
    assert {edge["id"] for edge in data["edges"]} == {
        "rel_graph_fact"
    }

    response = await client.get(
        "/api/v1/graph", params={"domain_id": "dom_missing"}
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40403


async def test_entity_and_relation_detail(client, app) -> None:
    await _seed(app)

    response = await client.get(
        "/api/v1/entities/ent_graph_grpo/detail"
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["entity"]["name"] == "GRPO"
    assert data["entity"]["degree"] == 2
    assert data["domain"]["name"] == "Graph Domain"
    assert len(data["evidence_links"]) == 1
    link = data["evidence_links"][0]
    assert link["source"]["title"] == "Graph extraction source A"
    assert link["source"]["url"] == "https://arxiv.org/abs/2601.11111"
    assert link["evidence_quote"] == (
        "GRPO was evaluated on MATH-500."
    )
    relation_by_id = {
        relation["id"]: relation for relation in data["relations"]
    }
    assert relation_by_id["rel_graph_fact"]["target_name"] == "MATH-500"
    assert relation_by_id["rel_graph_inferred"][
        "source_name"
    ] == "DeepSeek-R1"

    response = await client.get(
        "/api/v1/entities/ent_graph_inferred/detail"
    )
    assert response.status_code == 200
    inferred = response.json()["data"]["entity"]
    assert inferred["is_inferred"] is True
    assert inferred["inference_rationale"] == "系统推断的桥梁节点。"

    response = await client.get(
        "/api/v1/relations/rel_graph_fact/detail"
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["relation"]["relation_type"] == "EVALUATED_ON"
    assert data["source_entity"]["name"] == "GRPO"
    assert data["target_entity"]["name"] == "MATH-500"
    assert len(data["evidence_links"]) == 1


async def test_graph_detail_not_found(client) -> None:
    response = await client.get(
        "/api/v1/entities/ent_missing/detail"
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40404

    response = await client.get(
        "/api/v1/relations/rel_missing/detail"
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40405


async def test_graph_search_degrades_to_name_and_filters_visibility(
    client, app
) -> None:
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(SeedDomain(id="dom_other", name="Other Domain"))
        await session.flush()
        session.add(
            Entity(
                id="ent_graph_rejected",
                domain_id=DOMAIN_ID,
                name="GRPO Archive",
                normalized_name="grpo archive",
                aliases_json="[]",
                entity_type="CONCEPT",
                status="REJECTED",
            )
        )
        session.add(
            Entity(
                id="ent_graph_other",
                domain_id="dom_other",
                name="GRPO Other",
                normalized_name="grpo other",
                aliases_json="[]",
                entity_type="CONCEPT",
                status="VERIFIED",
            )
        )
        await session.commit()

    response = await client.get(
        "/api/v1/graph/search",
        params={"q": "GRPO", "domain_id": DOMAIN_ID},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["query"] == "GRPO"
    assert data["domain_id"] == DOMAIN_ID
    assert data["degraded"] is True
    assert data["mode"] == "name_fallback"
    assert "未配置向量检索模型" in (data["note"] or "")
    assert data["truncated"] is False
    assert [item["entity_id"] for item in data["items"]] == [
        "ent_graph_grpo"
    ]
    assert data["items"][0]["match_type"] == "name"
    assert data["items"][0]["similarity_score"] == 1.0
    assert data["items"][0]["domain_id"] == DOMAIN_ID
    assert data["items"][0]["degree"] == 2

    alias = await client.get(
        "/api/v1/graph/search",
        params={"q": "Group Relative", "domain_id": DOMAIN_ID},
    )
    assert alias.status_code == 200
    assert alias.json()["data"]["items"][0]["entity_id"] == (
        "ent_graph_grpo"
    )

    inferred = await client.get(
        "/api/v1/graph/search",
        params={"q": "Tree", "domain_id": DOMAIN_ID},
    )
    assert inferred.status_code == 200
    assert inferred.json()["data"]["items"][0]["entity_id"] == (
        "ent_graph_inferred"
    )
    assert inferred.json()["data"]["items"][0]["is_inferred"] is True

    missing = await client.get(
        "/api/v1/graph/search",
        params={"q": "GRPO", "domain_id": "dom_missing"},
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == 40403

    blank = await client.get(
        "/api/v1/graph/search",
        params={"q": "   ", "domain_id": DOMAIN_ID},
    )
    assert blank.status_code == 422
    assert blank.json()["code"] == 42200

    invalid = await client.get(
        "/api/v1/graph/search",
        params={"q": "GRPO", "top_k": 0},
    )
    assert invalid.status_code == 422
