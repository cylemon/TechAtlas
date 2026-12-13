from __future__ import annotations

import json

import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from app.capabilities.base import CapabilityContext
from app.capabilities.enrichment import ProposeDomainEnrichmentInput
from app.db.models import (
    AtlasAction,
    AtlasSession,
    BackgroundJob,
    Entity,
    EvidenceLink,
    Relation,
    SeedDomain,
)
from app.workflows.domain_enrichment import DomainEnrichmentService
from app.workflows.orphan_resolver import empty_resolution_summary

DOMAIN_ID = "dom_enrich"
SESSION_ID = "sess_enrich"


@pytest.fixture
async def enrichment_app(app):
    async with LifespanManager(app):
        yield app


class FakeEnrichmentRouter:
    def __init__(
        self,
        output: dict | None = None,
        error: Exception | None = None,
    ) -> None:
        self.output = output
        self.error = error
        self.calls: list[dict] = []

    async def chat_with_tools(
        self,
        *,
        messages,
        tools,
        temperature=0.4,
        selection=None,
        model=None,
    ):
        self.calls.append(
            {
                "messages": messages,
                "temperature": temperature,
            }
        )
        if self.error is not None:
            raise self.error
        return {
            "content": json.dumps(
                self.output or {}, ensure_ascii=False
            ),
            "tool_calls": [],
            "finish_reason": "stop",
            "usage": None,
        }


class FakeOrphanResolver:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def resolve_for_entities(self, **kwargs):
        self.calls.append(kwargs)
        return empty_resolution_summary(
            attempted=len(kwargs["entity_ids"])
        )


def _base_output(
    *,
    entities: list[dict] | None = None,
    relations: list[dict] | None = None,
) -> dict:
    return {
        "entities": entities
        if entities is not None
        else [
            {
                "name": "Blockchain",
                "entity_type": "CONCEPT",
                "custom_label": None,
                "custom_definition": None,
                "rationale": "领域基础概念。",
            },
            {
                "name": "Smart Contract",
                "entity_type": "TECHNIQUE",
                "custom_label": None,
                "custom_definition": None,
                "rationale": "区块链上的执行技术。",
            },
        ],
        "relations": relations
        if relations is not None
        else [
            {
                "source_name": "Blockchain",
                "relation_type": "DEPENDS_ON",
                "custom_label": None,
                "custom_definition": None,
                "target_name": "Smart Contract",
                "rationale": "智能合约依赖区块链账本。",
            }
        ],
        "inference_rationale": "基于领域元数据与现有图谱的推断。",
    }


async def _seed(app, *, with_existing: bool = True) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Blockchain",
                description="分布式账本与智能合约。",
                keywords_json=json.dumps(["区块链", "智能合约"]),
                core_questions_json=json.dumps(["如何扩展吞吐量？"]),
                is_active=True,
            )
        )
        await session.flush()
        session.add(
            AtlasSession(id=SESSION_ID, title="Enrichment")
        )
        if with_existing:
            session.add(
                Entity(
                    id="ent_kg",
                    domain_id=DOMAIN_ID,
                    name="Knowledge Graph",
                    normalized_name="knowledgegraph",
                    entity_type="CONCEPT",
                    status="VERIFIED",
                )
            )
        await session.commit()


async def _propose(
    app,
    *,
    entity_count: int | None = 5,
    relation_count: int | None = 5,
    instruction: str | None = "重点关注智能合约。",
) -> dict:
    ctx = CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=app.state.provider_router,
        settings=app.state.settings,
        session_id=SESSION_ID,
    )
    return await app.state.tool_registry.run_capability(
        "propose_domain_enrichment",
        ProposeDomainEnrichmentInput(
            domain_id=DOMAIN_ID,
            target_entity_count=entity_count,
            target_relation_count=relation_count,
            user_instruction=instruction,
        ),
        ctx,
    )


def _service(app, router, resolver) -> DomainEnrichmentService:
    return DomainEnrichmentService(
        app.state.session_factory,
        router,
        app.state.settings,
        app.state.background_job_service,
        orphan_resolver=resolver,
    )


async def _job_for_action(
    app, action_id: str
) -> BackgroundJob | None:
    async with app.state.session_factory() as session:
        return await session.scalar(
            select(BackgroundJob).where(
                BackgroundJob.action_id == action_id
            )
        )


async def _run_preview(
    app,
    proposal: dict,
    output: dict,
    *,
    resolver: FakeOrphanResolver | None = None,
) -> DomainEnrichmentService:
    router = FakeEnrichmentRouter(output)
    service = _service(app, router, resolver or FakeOrphanResolver())
    status = await service.run_job(proposal["preview_job_id"])
    assert status == "COMPLETED"
    return service


async def test_propose_creates_pending_action_without_graph_writes(
    enrichment_app,
) -> None:
    app = enrichment_app
    await _seed(app)

    result = await _propose(app)

    assert result["action_type"] == "DOMAIN_ENRICHMENT"
    assert result["options"] == []
    assert result["preview_status"] == "PENDING"
    assert result["preview_job_id"]
    assert result["requested_entity_count"] == 5
    assert result["requested_relation_count"] == 5
    async with app.state.session_factory() as session:
        action = await session.get(AtlasAction, result["action_id"])
        preview_job = await session.get(
            BackgroundJob, result["preview_job_id"]
        )
        entity_count = await session.scalar(
            select(func.count()).select_from(Entity)
        )
    assert action is not None
    assert action.status == "AWAITING_CONFIRMATION"
    payload = json.loads(action.result_json)
    assert payload["write_marker"] == "AI_INFERRED"
    assert payload["mode"] == "LLM_INFERRED"
    assert payload["preview_status"] == "PENDING"
    assert preview_job is not None
    assert preview_job.job_type == "DOMAIN_ENRICHMENT"
    assert json.loads(preview_job.input_json)["mode"] == "PREVIEW"
    assert entity_count == 1

    schemas = app.state.tool_registry.tool_schemas()
    names = {
        item["function"]["name"]
        for item in schemas
    }
    assert "propose_domain_enrichment" in names
    assert "execute_domain_enrichment" not in names


async def test_preview_then_confirm_writes_once(
    client, app
) -> None:
    await _seed(app)
    proposal = await _propose(app)
    assert proposal["options"] == []

    early = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "CONFIRM"},
    )
    assert early.status_code != 200

    await _run_preview(app, proposal, _base_output())
    fetched = await client.get(
        f"/api/v1/atlas/actions/{proposal['action_id']}"
    )
    preview = fetched.json()["data"]
    assert preview["status"] == "AWAITING_CONFIRMATION"
    assert preview["options"] == ["CONFIRM", "CANCEL"]
    assert preview["result"]["preview_status"] == "READY"
    assert len(preview["result"]["preview_items"]["entities"]) == 2

    first = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "CONFIRM"},
    )
    assert first.status_code == 200, first.text
    action = first.json()["data"]
    assert action["status"] == "COMPLETED"
    assert action["result"]["enrichment_result"]["added_entities"] == 2
    assert action["result"]["enrichment_result"]["added_relations"] == 1

    second = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "CONFIRM"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"]["status"] == "COMPLETED"

    async with app.state.session_factory() as session:
        inferred = await session.scalar(
            select(func.count())
            .select_from(Entity)
            .where(
                Entity.domain_id == DOMAIN_ID,
                Entity.is_inferred.is_(True),
            )
        )
    assert inferred == 2


async def test_cancel_action_does_not_create_job(client, app) -> None:
    await _seed(app)
    proposal = await _propose(app)

    response = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "CANCEL"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "CANCELLED"
    assert data["job_id"] is None
    assert await _job_for_action(app, proposal["action_id"]) is None


async def test_wrong_decision_is_rejected(client, app) -> None:
    await _seed(app)
    proposal = await _propose(app)

    response = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "SKIP"},
    )
    assert response.status_code == 422, response.text


async def test_preview_confirm_writes_inferred_graph_and_counts(
    client, app
) -> None:
    await _seed(app)
    output = _base_output(
        entities=[
            {
                "name": "Blockchain",
                "entity_type": "CONCEPT",
                "rationale": "领域基础概念。",
            },
            {
                "name": "Smart Contract",
                "entity_type": "TECHNIQUE",
                "rationale": "链上执行技术。",
            },
            {
                "name": "Knowledge Graph",
                "entity_type": "CONCEPT",
                "rationale": "已存在，应当去重。",
            },
        ],
        relations=[
            {
                "source_name": "Blockchain",
                "relation_type": "DEPENDS_ON",
                "target_name": "Smart Contract",
                "rationale": "依赖账本。",
            },
            {
                "source_name": "Blockchain",
                "relation_type": "DEPENDS_ON",
                "target_name": "Smart Contract",
                "rationale": "重复关系。",
            },
            {
                "source_name": "Blockchain",
                "relation_type": "APPLIES_TO",
                "target_name": "Missing Node",
                "rationale": "端点不存在。",
            },
        ],
    )
    proposal = await _propose(app)
    await _run_preview(app, proposal, output)

    async with app.state.session_factory() as session:
        action = await session.get(
            AtlasAction, proposal["action_id"]
        )
    assert action is not None
    preview_result = json.loads(action.result_json)
    assert preview_result["preview_status"] == "READY"
    assert len(
        preview_result["preview_items"]["entities"]
    ) == 2
    assert len(
        preview_result["preview_items"]["relations"]
    ) == 1
    assert preview_result["preview_counts"]["duplicates"] == 2
    assert preview_result["preview_counts"]["conflicts"] == 1
    async with app.state.session_factory() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(Entity)
                .where(Entity.is_inferred.is_(True))
            )
            == 0
        )

    confirmed = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "CONFIRM"},
    )
    assert confirmed.status_code == 200, confirmed.text
    action_data = confirmed.json()["data"]
    assert action_data["status"] == "COMPLETED"
    result = action_data["result"]["enrichment_result"]
    assert result["added_entities"] == 2
    assert result["added_relations"] == 1
    assert result["duplicates_count"] == 2
    assert result["conflicts_count"] == 1
    assert result["orphans_pending"] == 0

    async with app.state.session_factory() as session:
        entities = (
            await session.execute(
                select(Entity).where(
                    Entity.domain_id == DOMAIN_ID,
                    Entity.is_inferred.is_(True),
                )
            )
        ).scalars().all()
        relations = (
            await session.execute(
                select(Relation).where(
                    Relation.domain_id == DOMAIN_ID,
                    Relation.is_inferred.is_(True),
                )
            )
        ).scalars().all()
        evidence_count = await session.scalar(
            select(func.count())
            .select_from(EvidenceLink)
            .where(
                EvidenceLink.target_id.in_(
                    [entity.id for entity in entities]
                )
            )
        )

    assert len(entities) == 2
    assert all(entity.is_inferred for entity in entities)
    assert all(entity.proposed_by == "ATLAS_ENRICHMENT" for entity in entities)
    assert all(not entity.is_orphan for entity in entities)
    assert all(
        "基于领域元数据" in (entity.inference_rationale or "")
        for entity in entities
    )
    assert len(relations) == 1
    assert relations[0].is_inferred is True
    assert evidence_count == 0


async def test_unconnected_preview_node_stays_orphan(
    client, app
) -> None:
    await _seed(app, with_existing=False)
    output = _base_output(
        entities=[
            {
                "name": "Autonomous Planning",
                "entity_type": "CONCEPT",
                "rationale": "暂无已知关系。",
            }
        ],
        relations=[],
    )
    proposal = await _propose(app)
    await _run_preview(app, proposal, output)

    confirmed = await client.post(
        f"/api/v1/atlas/actions/{proposal['action_id']}/execute",
        json={"decision": "CONFIRM"},
    )
    assert confirmed.status_code == 200, confirmed.text
    result = confirmed.json()["data"]["result"][
        "enrichment_result"
    ]
    assert result["orphans_pending"] == 1

    async with app.state.session_factory() as session:
        entity = await session.scalar(
            select(Entity).where(
                Entity.name == "Autonomous Planning"
            )
        )
    assert entity is not None
    assert entity.is_orphan is True


async def test_preview_failure_can_retry(client, app) -> None:
    await _seed(app)
    router = FakeEnrichmentRouter(error=RuntimeError("boom"))
    service = _service(app, router, FakeOrphanResolver())
    proposal = await _propose(app)

    assert (
        await service.run_job(proposal["preview_job_id"])
        == "FAILED"
    )
    failed = await client.get(
        f"/api/v1/atlas/actions/{proposal['action_id']}"
    )
    failed_data = failed.json()["data"]
    assert failed_data["status"] == "AWAITING_CONFIRMATION"
    assert failed_data["result"]["preview_status"] == "FAILED"
    assert failed_data["options"] == ["CANCEL"]

    retried = await client.post(
        f"/api/v1/background-jobs/{proposal['preview_job_id']}/retry"
    )
    assert retried.status_code == 200, retried.text
    router.error = None
    router.output = _base_output()
    assert (
        await service.run_job(proposal["preview_job_id"])
        == "COMPLETED"
    )
    ready = await client.get(
        f"/api/v1/atlas/actions/{proposal['action_id']}"
    )
    ready_data = ready.json()["data"]
    assert ready_data["result"]["preview_status"] == "READY"
    assert ready_data["options"] == ["CONFIRM", "CANCEL"]


async def test_cancel_preview_job_skips_execution(
    client, app
) -> None:
    await _seed(app)
    router = FakeEnrichmentRouter(_base_output())
    service = _service(app, router, FakeOrphanResolver())
    proposal = await _propose(app)

    cancelled = await client.post(
        f"/api/v1/background-jobs/{proposal['preview_job_id']}/cancel"
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "CANCELLED"
    assert (
        await service.run_job(proposal["preview_job_id"])
        == "SKIPPED"
    )

    async with app.state.session_factory() as session:
        inferred_count = await session.scalar(
            select(func.count())
            .select_from(Entity)
            .where(Entity.is_inferred.is_(True))
        )
    assert inferred_count == 0
