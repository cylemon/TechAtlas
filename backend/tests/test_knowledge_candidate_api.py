from __future__ import annotations

import json

import pytest
from asgi_lifespan import LifespanManager

from app.db.models import (
    BackgroundJob,
    Entity,
    ProposalJudgment,
    SeedDomain,
)
from app.normalization import normalize_name

DOMAIN_ID = "dom_kc_api"
ENTITY_ID = "ent_kc_api"


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Candidate API",
                description="候选知识 API 测试。",
                is_active=True,
            )
        )
        await session.flush()
        session.add_all(
            [
                Entity(
                    id="ent_kc_api_root",
                    domain_id=DOMAIN_ID,
                    name="Candidate API",
                    normalized_name=normalize_name(
                        "Candidate API"
                    ),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    is_root=True,
                    status="VERIFIED",
                ),
                Entity(
                    id=ENTITY_ID,
                    domain_id=DOMAIN_ID,
                    name="GRPO",
                    normalized_name=normalize_name("GRPO"),
                    aliases_json="[]",
                    entity_type="TECHNIQUE",
                    is_inferred=True,
                    is_orphan=True,
                    status="PENDING_ADMISSION",
                ),
            ]
        )
        await session.commit()


@pytest.mark.asyncio
async def test_global_list_patch_retry_and_orphan_only(
    running_app, client
) -> None:
    app = running_app
    await _seed(app)

    listed = await client.get("/api/v1/knowledge-candidates")
    assert listed.status_code == 200, listed.text
    data = listed.json()["data"]
    assert data["domain_id"] is None
    assert data["counts"]["entities"] == 1
    item = data["items"][0]
    assert item["domain_id"] == DOMAIN_ID
    assert item["domain_name"] == "Candidate API"
    assert item["integration"]["status"] == "NOT_STARTED"

    patched = await client.patch(
        f"/api/v1/knowledge-candidates/ENTITY/{ENTITY_ID}",
        json={"name": "Group Relative Policy"},
    )
    assert patched.status_code == 200, patched.text
    assert (
        patched.json()["data"]["name"]
        == "Group Relative Policy"
    )
    assert (
        patched.json()["data"]["integration"]["status"]
        == "REINTEGRATING"
    )

    retried = await client.post(
        f"/api/v1/knowledge-candidates/ENTITY/{ENTITY_ID}"
        "/integration/retry"
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["job_id"]

    orphan = await client.post(
        f"/api/v1/knowledge-candidates/ENTITY/{ENTITY_ID}"
        "/integration/orphan-only"
    )
    assert orphan.status_code == 200, orphan.text
    assert (
        orphan.json()["data"]["integration"]["preview"]["mode"]
        == "ORPHAN_ONLY"
    )

    accepted = await client.post(
        f"/api/v1/domains/{DOMAIN_ID}/knowledge-candidates/accept",
        json={"entity_ids": [ENTITY_ID], "relation_ids": []},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["accepted_entity_ids"] == [
        ENTITY_ID
    ]
    async with app.state.session_factory() as session:
        entity = await session.get(Entity, ENTITY_ID)
        assert entity is not None
        assert entity.status == "VERIFIED"


@pytest.mark.asyncio
async def test_failed_proposal_judgment_can_be_retried(
    running_app, client
) -> None:
    app = running_app
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            ProposalJudgment(
                id="pj_kc_api",
                proposal_kind="ENTITY",
                origin="CONVERSATION",
                trust_mode="DECLARED",
                target_domain_id=DOMAIN_ID,
                normalized_key="reranking",
                proposed_name="Reranking",
                payload_json=json.dumps(
                    {
                        "kind": "ENTITY",
                        "origin": "CONVERSATION",
                        "domain_id": DOMAIN_ID,
                        "entity": {
                            "name": "Reranking",
                            "entity_type": "TECHNIQUE",
                        },
                    }
                ),
                status="FAILED",
                reasons_json='["模型超时"]',
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/proposals/judgments/pj_kc_api/retry"
    )
    assert response.status_code == 200, response.text
    job_id = response.json()["data"]["job_id"]
    assert job_id
    fetched = await client.get(
        "/api/v1/proposals/judgments/pj_kc_api"
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["status"] == "JUDGING"
    async with app.state.session_factory() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job is not None
        assert job.job_type == "PROPOSAL_JUDGMENT"
        assert job.status == "PENDING"
        payload = json.loads(job.input_json)
        assert payload["kind"] == "ENTITY"
