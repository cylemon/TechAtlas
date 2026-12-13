from __future__ import annotations

import json

from sqlalchemy import select

from app.capabilities.base import CapabilityContext
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    DomainSource,
    ProposalJudgment,
)
from app.proposals.types import ProposalReceipt
from app.workflows.prompts import ATLAS_SYSTEM_PROMPT
from tests.helpers import create_domain_direct


async def _add_candidate(
    app,
    *,
    candidate_id: str = "cand_ready",
    name: str = "Graph Retrieval",
    status: str = "PENDING_CONFIRMATION",
    judgment_status: str = "ACCEPTED",
    source_plan: dict | None = None,
    source_plan_status: str = "NO_MATCH",
    validation: dict | None = None,
    with_judgment: bool = True,
) -> None:
    async with app.state.session_factory() as session:
        judgment_id = None
        if with_judgment:
            judgment_id = f"pj_{candidate_id}"
            session.add(
                ProposalJudgment(
                    id=judgment_id,
                    proposal_kind="DOMAIN",
                    origin="CONVERSATION",
                    trust_mode="DECLARED",
                    normalized_key=name.casefold().replace(" ", ""),
                    proposed_name=name,
                    status=judgment_status,
                    verdict="DOMAIN",
                    pending_item_id=candidate_id,
                    validation_json=json.dumps(
                        validation
                        or {"ready": True, "hard_errors": []}
                    ),
                )
            )
        session.add(
            CandidateDomainPool(
                id=candidate_id,
                candidate_name=name,
                normalized_key=name.casefold().replace(" ", ""),
                origins_json='["CONVERSATION"]',
                status=status,
                judgment_id=judgment_id,
                description=(
                    "Graph Retrieval 研究如何用图结构组织与检索知识，"
                    "服务于复杂问答与智能体推理。"
                ),
                aliases_json='["图检索"]',
                keywords_json='["GraphRAG", "Knowledge Graph"]',
                admission_json=json.dumps(
                    {"decision": "DOMAIN", "reasons": ["测试准入。"]}
                ),
                validation_json=json.dumps(
                    validation
                    or {
                        "ready": True,
                        "hard_errors": [],
                        "warnings": [],
                    }
                ),
                source_plan_json=json.dumps(
                    source_plan or {"items": [], "status": "NO_MATCH"},
                    ensure_ascii=False,
                ),
                source_plan_status=source_plan_status,
            )
        )
        await session.commit()


async def test_overview_lists_only_pending_candidates(client, app):
    await _add_candidate(app)
    await _add_candidate(
        app,
        candidate_id="cand_promoted",
        name="Promoted Domain",
        status="PROMOTED",
        judgment_status="ACCEPTED",
    )

    response = await client.get("/api/v1/evolution/overview")
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert [item["id"] for item in payload["items"]] == [
        "cand_ready"
    ]
    assert payload["counts"] == {
        "PENDING_CONFIRMATION": 1,
        "PROMOTED": 1,
        "DELETED": 0,
    }
    item = payload["items"][0]
    assert item["status"] == "PENDING_CONFIRMATION"
    assert item["judgment"]["status"] == "ACCEPTED"
    assert item["judgment_status"] == "ACCEPTED"


async def test_substantive_edit_queues_rejudge(client, app):
    await _add_candidate(app)

    response = await client.patch(
        "/api/v1/evolution/candidates/cand_ready",
        json={"description": "用户修改后的领域定义。"},
    )
    assert response.status_code == 200, response.text
    candidate = response.json()["data"]
    assert candidate["rejudging"] is True
    assert candidate["judgment_status"] == "JUDGING"
    assert candidate["validation"]["ready"] is False

    async with app.state.session_factory() as session:
        job = (
            await session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.job_type == "PROPOSAL_JUDGMENT",
                    BackgroundJob.candidate_id == "cand_ready",
                )
            )
        ).scalars().first()
        assert job is not None
        assert job.status == "PENDING"

    promote = await client.post(
        "/api/v1/evolution/candidates/cand_ready/promote",
        json={"create_active": True},
    )
    assert promote.status_code == 409
    assert promote.json()["code"] == 40906


async def test_non_substantive_alias_edit_does_not_rejudge(
    client, app
):
    await _add_candidate(app)
    response = await client.patch(
        "/api/v1/evolution/candidates/cand_ready",
        json={"aliases": ["图检索", "Graph RAG"]},
    )
    assert response.status_code == 200, response.text
    candidate = response.json()["data"]
    assert candidate["rejudging"] is False
    assert candidate["aliases"] == ["图检索", "Graph RAG"]


async def test_rejudge_endpoint_queues_background_job(client, app):
    await _add_candidate(app)
    response = await client.post(
        "/api/v1/evolution/candidates/cand_ready/rejudge"
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["status"] == "JUDGING"
    assert payload["job_id"]
    async with app.state.session_factory() as session:
        job = await session.get(
            BackgroundJob, payload["job_id"]
        )
        assert job is not None
        assert job.job_type == "PROPOSAL_JUDGMENT"


async def test_promote_requires_accepted_judgment(client, app):
    await _add_candidate(
        app, judgment_status="NEEDS_FIX"
    )
    response = await client.post(
        "/api/v1/evolution/candidates/cand_ready/promote",
        json={"create_active": True},
    )
    assert response.status_code == 409
    assert response.json()["code"] == 40906


async def test_promote_without_judgment_is_rejected(client, app):
    await _add_candidate(app, with_judgment=False)
    response = await client.post(
        "/api/v1/evolution/candidates/cand_ready/promote",
        json={"create_active": True},
    )
    assert response.status_code == 409
    assert response.json()["code"] == 40906


async def test_promote_with_pending_source_plan_requires_opt_in(
    client, app
):
    await _add_candidate(
        app,
        source_plan_status="DISCOVERING",
        source_plan={"items": []},
    )
    response = await client.post(
        "/api/v1/evolution/candidates/cand_ready/promote",
        json={"create_active": True},
    )
    assert response.status_code == 409

    response = await client.post(
        "/api/v1/evolution/candidates/cand_ready/promote",
        json={
            "create_active": True,
            "allow_no_sources": True,
        },
    )
    assert response.status_code == 200, response.text
    promoted = response.json()["data"]
    assert promoted["status"] == "PROMOTED"
    assert promoted["promoted_domain_id"].startswith("dom_")


async def test_promote_binds_planned_source_as_user(client, app):
    source_response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Graph Feed",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": "https://example.com/graph.xml",
            "adapter_config": {},
        },
    )
    assert source_response.status_code == 200
    source = source_response.json()["data"]

    await _add_candidate(
        app,
        source_plan_status="READY",
        source_plan={
            "items": [
                {
                    "mode": "EXISTING",
                    "existing_source_id": source["id"],
                    "name": "Graph Feed",
                    "adapter_type": "RSS_ATOM",
                    "endpoint_or_query": (
                        "https://example.com/graph.xml"
                    ),
                    "adapter_config": {},
                    "fetch_interval_sec": 21600,
                    "origin": "USER",
                    "validation_status": "VALID",
                }
            ]
        },
        validation={
            "ready": True,
            "hard_errors": [],
            "user_edited_fields": ["source_plan"],
        },
    )
    response = await client.post(
        "/api/v1/evolution/candidates/cand_ready/promote",
        json={"create_active": True},
    )
    assert response.status_code == 200, response.text
    promoted = response.json()["data"]
    domain_id = promoted["promoted_domain_id"]

    async with app.state.session_factory() as session:
        binding = await session.get(
            DomainSource, (domain_id, source["id"])
        )
        assert binding is not None
        assert binding.bound_by == "USER"


async def test_delete_candidate_removes_judgment(client, app):
    await _add_candidate(app)
    response = await client.delete(
        "/api/v1/evolution/candidates/cand_ready"
    )
    assert response.status_code == 200, response.text
    async with app.state.session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, "cand_ready"
        )
        judgment = await session.get(
            ProposalJudgment, "pj_cand_ready"
        )
        assert candidate is None
        assert judgment is None


async def test_patch_rejects_duplicate_candidate_name(client, app):
    domain = await create_domain_direct(app, name="AI Agent")
    assert domain["id"]
    await _add_candidate(app)
    await _add_candidate(
        app,
        candidate_id="cand_other",
        name="Other Domain",
    )
    response = await client.patch(
        "/api/v1/evolution/candidates/cand_other",
        json={"candidate_name": "Graph Retrieval"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == 42205


async def test_propose_domain_tool_returns_pipeline_receipt(
    client, app
):
    async def fake_submit(request, **kwargs):
        return ProposalReceipt(
            status="CREATED",
            judgment_id="pj_tool",
            judgment_status="ACCEPTED",
            candidate_id="cand_tool",
            message="候选领域已创建。",
        )

    app.state.proposal_pipeline.submit_domain = fake_submit
    ctx = CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=app.state.provider_router,
        settings=app.state.settings,
    )
    result = await app.state.tool_registry.execute(
        "propose_domain",
        {
            "candidate_name": "Graph Retrieval",
            "user_intent": "持续跟踪 GraphRAG",
        },
        ctx,
    )
    assert result.ok
    assert result.data["status"] == "CREATED"
    assert result.data["candidate_id"] == "cand_tool"
    assert "propose_domain" in ATLAS_SYSTEM_PROMPT
    assert "propose_knowledge" in ATLAS_SYSTEM_PROMPT
    assert "propose_intel_submission" not in ATLAS_SYSTEM_PROMPT
    assert "propose_graph_create" not in ATLAS_SYSTEM_PROMPT
    assert "create_domain_candidate" not in ATLAS_SYSTEM_PROMPT


async def test_propose_knowledge_tool_maps_context_and_relation_group(
    client, app,
):
    calls: list = []

    async def fake_submit(request, **kwargs):
        calls.append((request, kwargs))
        return ProposalReceipt(
            status="CREATED",
            judgment_id="pj_knowledge",
            judgment_status="ACCEPTED",
            item_ids=["ent_tool"],
            trust="INFERRED",
            integration_status="INTEGRATING",
            message="候选知识已创建。",
        )

    app.state.proposal_pipeline.submit_knowledge = fake_submit
    ctx = CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=app.state.provider_router,
        settings=app.state.settings,
        domain_id="dom_context",
    )
    entity_result = await app.state.tool_registry.execute(
        "propose_knowledge",
        {
            "kind": "ENTITY",
            "entity": {
                "name": "Reranking",
                "entity_type": "TECHNIQUE",
                "aliases": ["重排序"],
            },
            "user_evidence": {
                "title": "Reranking note",
                "quote": "Reranking improves retrieval.",
                "source_text": "Reranking improves retrieval.",
            },
            "rationale": "用户要求加入当前领域。",
        },
        ctx,
    )
    assert entity_result.ok, entity_result.error_message
    assert entity_result.data["item_ids"] == ["ent_tool"]
    request, _kwargs = calls[0]
    assert request.kind == "ENTITY"
    assert request.domain_id == "dom_context"
    assert request.entity.name == "Reranking"
    assert request.entity.entity_type == "TECHNIQUE"
    assert request.user_evidence is not None
    assert request.user_evidence.quote == (
        "Reranking improves retrieval."
    )

    relation_result = await app.state.tool_registry.execute(
        "propose_knowledge",
        {
            "kind": "RELATION",
            "domain_name": "RAG",
            "relation": {
                "source_name": "Graph Retrieval",
                "relation_type": "USES",
                "target_name": "Vector Index",
            },
            "co_proposed_entities": [
                {
                    "name": "Graph Retrieval",
                    "entity_type": "CONCEPT",
                },
                {
                    "name": "Vector Index",
                    "entity_type": "TOOL",
                },
            ],
            "rationale": "两个端点一并提议。",
        },
        ctx,
    )
    assert relation_result.ok, relation_result.error_message
    request, _kwargs = calls[1]
    assert request.kind == "RELATION"
    assert request.domain_id == "dom_context"
    assert request.domain_name == "RAG"
    assert request.relation.relation_type == "USES"
    assert [item.name for item in request.co_proposed_entities] == [
        "Graph Retrieval",
        "Vector Index",
    ]

    invalid = await app.state.tool_registry.execute(
        "propose_knowledge",
        {
            "kind": "ENTITY",
            "entity": {"name": "Reranking"},
            "relation": {
                "source_name": "A",
                "relation_type": "USES",
                "target_name": "B",
            },
        },
        ctx,
    )
    assert invalid.ok is False
