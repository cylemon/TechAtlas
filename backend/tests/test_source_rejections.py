from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    DataSource,
    DomainSource,
    SeedDomain,
    SourceRejection,
)
from app.services.source_registry import (
    add_user_rejection,
    suggestion_key,
)
from app.services.source_rejections import (
    active_rejection_keys,
    rejection_keys,
    sync_candidate_rejections,
)

DOMAIN_ID = "dom_reject"
CANDIDATE_ID = "cand_reject"


async def _seed_domain(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="AI Agent",
                is_active=True,
            )
        )
        await session.commit()


async def _seed_source(app) -> str:
    async with app.state.session_factory() as session:
        source = DataSource(
            id="ds_reject",
            name="Rejected Feed",
            adapter_type="RSS_ATOM",
            endpoint_or_query="https://example.com/rejected.xml",
            adapter_config_json="{}",
            status="ACTIVE",
        )
        session.add(source)
        await session.commit()
    return source.id


async def _seed_candidate(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id=CANDIDATE_ID,
                candidate_name="Agent Safety",
                normalized_key="agent safety",
                status="PENDING_CONFIRMATION",
            )
        )
        await session.commit()


async def test_user_rejection_dual_writes_and_restore_does_not_rebind(
    client, app
) -> None:
    await _seed_domain(app)
    source_id = await _seed_source(app)
    async with app.state.session_factory() as session:
        await add_user_rejection(
            session,
            domain_id=DOMAIN_ID,
            keys=[source_id, suggestion_key("RSS_ATOM", "https://example.com/rejected.xml")],
        )
        await session.commit()

    response = await client.get(
        f"/api/v1/domains/{DOMAIN_ID}/source-rejections"
    )
    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert len(items) == 2
    assert {item["origin"] for item in items} == {"USER"}

    rejection_id = items[0]["rejection_id"]
    restored = await client.post(
        f"/api/v1/domains/{DOMAIN_ID}/source-rejections/"
        f"{rejection_id}/restore"
    )
    assert restored.status_code == 200
    body = restored.json()["data"]
    assert body["restored"] is True
    assert body["re_evaluated"] is False

    async with app.state.session_factory() as session:
        domain = await session.get(SeedDomain, DOMAIN_ID)
        assert domain is not None
        assert body["source_key"] not in json.loads(
            domain.source_rejections_json
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(DomainSource)
                .where(DomainSource.domain_id == DOMAIN_ID)
            )
            == 0
        )


async def test_workflow_rejection_expiry_is_ignored(
    client, app
) -> None:
    await _seed_domain(app)
    async with app.state.session_factory() as session:
        domain = await session.get(SeedDomain, DOMAIN_ID)
        assert domain is not None
        session.add(
            SourceRejection(
                id="rej_expired",
                domain_id=DOMAIN_ID,
                source_key="sug_expired",
                origin="WORKFLOW",
                created_at=utcnow() - timedelta(days=61),
                expires_at=utcnow() - timedelta(days=1),
            )
        )
        await session.commit()
        assert (
            await active_rejection_keys(
                session, domain_id=DOMAIN_ID
            )
            == set()
        )
        assert (
            await rejection_keys(
                session,
                domain_id=DOMAIN_ID,
                domain=domain,
            )
            == set()
        )

    async with app.state.session_factory() as session:
        row = await session.get(SourceRejection, "rej_expired")
        assert row is not None
        row.expires_at = utcnow() + timedelta(days=30)
        await session.commit()
        assert await active_rejection_keys(
            session, domain_id=DOMAIN_ID
        ) == {"sug_expired"}


async def test_candidate_rejection_restore(
    client, app
) -> None:
    await _seed_candidate(app)
    async with app.state.session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, CANDIDATE_ID
        )
        assert candidate is not None
        candidate.user_rejected_source_ids_json = json.dumps(
            ["sug_candidate"]
        )
        await sync_candidate_rejections(
            session,
            candidate_id=CANDIDATE_ID,
            keys=["sug_candidate"],
        )
        await session.commit()

    response = await client.get(
        f"/api/v1/evolution/candidates/{CANDIDATE_ID}"
        "/source-rejections"
    )
    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert len(items) == 1
    rejection_id = items[0]["rejection_id"]

    restored = await client.post(
        f"/api/v1/evolution/candidates/{CANDIDATE_ID}"
        f"/source-rejections/{rejection_id}/restore"
    )
    assert restored.status_code == 200
    async with app.state.session_factory() as session:
        candidate = await session.get(
            CandidateDomainPool, CANDIDATE_ID
        )
        assert candidate is not None
        assert json.loads(
            candidate.user_rejected_source_ids_json
        ) == []
        assert (
            await session.scalar(
                select(func.count())
                .select_from(SourceRejection)
                .where(
                    SourceRejection.candidate_id == CANDIDATE_ID
                )
            )
            == 0
        )


async def test_reevaluate_restores_and_enqueues_discovery(
    client, app
) -> None:
    await _seed_domain(app)
    async with app.state.session_factory() as session:
        session.add(
            SourceRejection(
                id="rej_reeval",
                domain_id=DOMAIN_ID,
                source_key="sug_reeval",
                origin="WORKFLOW",
                created_at=utcnow(),
                expires_at=utcnow() + timedelta(days=30),
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/v1/domains/{DOMAIN_ID}/source-rejections/"
        "rej_reeval/re-evaluate"
    )
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["re_evaluated"] is True
    assert body["job_id"]
    async with app.state.session_factory() as session:
        job = await session.get(BackgroundJob, body["job_id"])
        assert job is not None
        assert job.job_type == "SOURCE_DISCOVERY"
        assert job.domain_id == DOMAIN_ID
