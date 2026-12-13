from __future__ import annotations

import json

import pytest
from asgi_lifespan import LifespanManager

from app.db.models import (
    AtlasSession,
    BackgroundJob,
    Entity,
    KnowledgeIntegration,
    ProposalJudgment,
    SeedDomain,
)
from app.normalization import normalize_name

DOMAIN_ID = "dom_events"
SESSION_ID = "sess_events"


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


async def _seed(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Event Domain",
                is_active=True,
            )
        )
        session.add(
            AtlasSession(id=SESSION_ID, title="Events")
        )
        await session.commit()


async def test_auxiliary_messages_are_not_model_history(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    service = app.state.atlas_session_service
    await service.append_system_event(
        SESSION_ID,
        "KNOWLEDGE_INTEGRATION_READY",
        "候选知识整合预览已生成。",
        {"item_id": "ent_events"},
    )
    await service.append_proposal_receipt(
        SESSION_ID,
        {
            "status": "CREATED",
            "judgment_id": "pj_events",
            "message": "候选领域已创建。",
        },
        provider_id="fake",
        model_id="fake-model",
        model_display_name="Fake Model",
    )

    history = await service.recent_chat_messages(SESSION_ID)
    assert history == []

    detail = await service.get_detail(SESSION_ID)
    kinds = [message["kind"] for message in detail["messages"]]
    assert kinds == ["SYSTEM_EVENT", "PROPOSAL_RESULT"]
    assert detail["messages"][0]["role"] == "system"
    assert detail["messages"][0]["metadata"]["event_type"] == (
        "KNOWLEDGE_INTEGRATION_READY"
    )
    assert detail["messages"][1]["metadata"]["receipt"][
        "judgment_id"
    ] == "pj_events"


async def test_notifier_emits_judgment_and_integration_events(
    running_app,
) -> None:
    app = running_app
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            ProposalJudgment(
                id="pj_events",
                proposal_kind="ENTITY",
                origin="CONVERSATION",
                trust_mode="DECLARED",
                target_domain_id=DOMAIN_ID,
                origin_session_id=SESSION_ID,
                normalized_key="grpo",
                proposed_name="GRPO",
                payload_json="{}",
                status="ACCEPTED",
                verdict="ACCEPT",
                pending_item_id="ent_events",
            )
        )
        session.add(
            Entity(
                id="ent_events",
                domain_id=DOMAIN_ID,
                name="GRPO",
                normalized_name=normalize_name("GRPO"),
                aliases_json="[]",
                entity_type="TECHNIQUE",
                status="PENDING_ADMISSION",
                judgment_id="pj_events",
            )
        )
        await session.flush()
        session.add(
            KnowledgeIntegration(
                item_id="ent_events",
                item_type="ENTITY",
                domain_id=DOMAIN_ID,
                judgment_id="pj_events",
                status="READY",
            )
        )
        session.add(
            BackgroundJob(
                id="job_judgment_events",
                job_type="PROPOSAL_JUDGMENT",
                status="COMPLETED",
                trigger_source="EVENT",
                input_json=json.dumps(
                    {"kind": "ENTITY", "judgment_id": "pj_events"}
                ),
                result_json=json.dumps(
                    {"judgment_id": "pj_events"}
                ),
            )
        )
        session.add(
            BackgroundJob(
                id="job_integration_events",
                job_type="KNOWLEDGE_INTEGRATION",
                status="COMPLETED",
                domain_id=DOMAIN_ID,
                pending_item_id="ent_events",
                trigger_source="EVENT",
                input_json=json.dumps(
                    {"item_id": "ent_events", "item_type": "ENTITY"}
                ),
                result_json=json.dumps(
                    {"item_id": "ent_events", "status": "READY"}
                ),
            )
        )
        await session.commit()

    notifier = app.state.proposal_event_notifier
    await notifier.notify_job_finished("job_judgment_events")
    await notifier.notify_job_finished("job_integration_events")

    detail = await app.state.atlas_session_service.get_detail(
        SESSION_ID
    )
    events = [
        message
        for message in detail["messages"]
        if message["kind"] == "SYSTEM_EVENT"
    ]
    assert len(events) == 2
    event_types = {
        message["metadata"]["event_type"] for message in events
    }
    assert event_types == {
        "PROPOSAL_JUDGMENT_COMPLETED",
        "KNOWLEDGE_INTEGRATION_READY",
    }
    integration_event = next(
        message
        for message in events
        if message["metadata"]["event_type"]
        == "KNOWLEDGE_INTEGRATION_READY"
    )
    assert integration_event["metadata"]["payload"]["item_id"] == (
        "ent_events"
    )


async def test_notifier_skips_machine_origin(running_app) -> None:
    app = running_app
    await _seed(app)
    async with app.state.session_factory() as session:
        session.add(
            ProposalJudgment(
                id="pj_machine",
                proposal_kind="ENTITY",
                origin="EXTRACTION",
                trust_mode="EVIDENCE_GATED",
                target_domain_id=DOMAIN_ID,
                origin_session_id=None,
                normalized_key="grpo",
                proposed_name="GRPO",
                payload_json="{}",
                status="ACCEPTED",
                verdict="ACCEPT",
            )
        )
        await session.flush()
        session.add(
            BackgroundJob(
                id="job_machine",
                job_type="PROPOSAL_JUDGMENT",
                status="COMPLETED",
                trigger_source="EVENT",
                input_json=json.dumps(
                    {"judgment_id": "pj_machine"}
                ),
            )
        )
        await session.commit()
    await app.state.proposal_event_notifier.notify_job_finished(
        "job_machine"
    )
    detail = await app.state.atlas_session_service.get_detail(
        SESSION_ID
    )
    assert detail["messages"] == []
