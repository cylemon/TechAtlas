from __future__ import annotations

import json
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.base import utcnow
from app.db.models import (
    AtlasAction,
    AtlasSession,
    BackgroundJob,
    Briefing,
    DomainSource,
    Entity,
    EvidenceLink,
    Relation,
    SeedDomain,
    Source,
    SourceDomainProcessing,
)
from app.services.domains import is_domain_name_conflict
from tests.helpers import create_domain_direct

FEED_URL = "https://example.com/domain-feed.xml"


async def _create_source(
    client,
    *,
    name: str = "Agent RSS",
    endpoint: str = FEED_URL,
) -> dict:
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": name,
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": endpoint,
            "adapter_config": {},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _create_domain(
    app,
    *,
    name: str = "AI Agent",
    channel_ids: list[str] | None = None,
    **overrides,
) -> dict:
    return await create_domain_direct(
        app,
        name=name,
        channel_ids=channel_ids,
        **overrides,
    )


async def _count_rows(app, model) -> int:
    async with app.state.session_factory() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(model)
            )
            or 0
        )


async def test_create_list_and_update_domain(client, app) -> None:
    response = await client.get("/api/v1/domains")
    assert response.status_code == 200
    assert response.json()["data"]["items"] == []

    source_one = await _create_source(
        client, name="Agent RSS", endpoint=FEED_URL
    )
    source_two = await _create_source(
        client,
        name="Robotics RSS",
        endpoint="https://example.com/robotics.xml",
    )

    domain = await _create_domain(
        app,
        channel_ids=[source_one["id"], source_one["id"], source_two["id"]],
        enqueue_profile=True,
    )
    assert domain["id"].startswith("dom_")
    assert domain["name"] == "AI Agent"
    assert domain["description"] is None
    assert domain["keywords"] == []
    assert domain["core_questions"] == []
    assert domain["profile_job"]["status"] == "PENDING"
    assert domain["profile_job"]["job_id"].startswith("job_")
    assert domain["is_active"] is True
    assert domain["channel_count"] == 2
    assert [channel["id"] for channel in domain["channels"]] == [
        source_one["id"],
        source_two["id"],
    ]
    # Every domain starts with its root anchor node.
    assert domain["entity_count"] == 1

    response = await client.get("/api/v1/domains")
    items = response.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["id"] == domain["id"]

    response = await client.patch(
        f"/api/v1/domains/{domain['id']}",
        json={"is_active": False},
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["description"] is None
    assert updated["is_active"] is False
    # PATCH 省略 channel_ids 时不修改订阅。
    assert updated["channel_count"] == 2

    # 领域名称与章程字段可由用户在编辑表单中直接修改。
    response = await client.patch(
        f"/api/v1/domains/{domain['id']}",
        json={"name": "Renamed Domain"},
    )
    assert response.status_code == 200, response.text
    renamed = response.json()["data"]
    assert renamed["name"] == "Renamed Domain"
    assert "AI Agent" in renamed["aliases"]

    for payload, expected in (
        ("description", "用户写入的描述。"),
        ("keywords", ["user-keyword"]),
        ("core_questions", ["用户写入的问题？"]),
    ):
        response = await client.patch(
            f"/api/v1/domains/{domain['id']}",
            json={payload: expected},
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data[payload] == expected

    # 正式领域的信源订阅只能通过 DOMAIN_REVISION 确认修改；PATCH 只
    # 控制启停状态，不再接受 channel_ids。
    for payload in (
        {"channel_ids": None},
        {"channel_ids": [source_two["id"]]},
    ):
        response = await client.patch(
            f"/api/v1/domains/{domain['id']}",
            json=payload,
        )
        assert response.status_code == 422

    response = await client.put(
        f"/api/v1/domains/{domain['id']}/channels",
        json={"channel_ids": [source_two["id"]]},
    )
    assert response.status_code == 200, response.text
    assert [
        channel["id"]
        for channel in response.json()["data"]["channels"]
    ] == [source_two["id"]]

    response = await client.put(
        f"/api/v1/domains/{domain['id']}/channels",
        json={"channel_ids": [source_one["id"], source_two["id"]]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["channel_count"] == 2

    response = await client.get(f"/api/v1/domains/{domain['id']}")
    assert response.status_code == 200
    assert response.json()["data"]["id"] == domain["id"]

    # 手动重新生成画像的入口已移除；画像只用于存量一次性补齐。
    response = await client.post(
        f"/api/v1/domains/{domain['id']}/profile"
    )
    assert response.status_code in {404, 405}


async def test_manual_domain_create_endpoint_is_removed(
    client,
) -> None:
    response = await client.post(
        "/api/v1/domains", json={"name": "具身智能"}
    )
    assert response.status_code in {404, 405}


async def test_missing_domain_errors(client) -> None:
    response = await client.patch(
        "/api/v1/domains/dom_missing",
        json={"is_active": False},
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40403

    response = await client.get("/api/v1/domains/dom_missing")
    assert response.status_code == 404
    assert response.json()["code"] == 40403


async def test_domain_subscription_drives_data_source_schedule(
    client, app
) -> None:
    source = await _create_source(client)

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["scheduled"] is False
    assert item["schedule_reason"] == "NO_ACTIVE_DOMAIN"

    domain = await _create_domain(
        app, channel_ids=[source["id"]]
    )

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["scheduled"] is True
    assert item["schedule_reason"] == "SCHEDULED"
    assert item["bound_domain_count"] == 1
    assert item["active_bound_domain_count"] == 1
    assert item["bound_domains"][0] == {
        "id": domain["id"],
        "name": "AI Agent",
        "is_active": True,
        "bound_by": "USER",
        "auto_managed": False,
        "coverage_status": "PENDING",
        "last_relevant_at": None,
        "relevant_item_count": 0,
        "zero_relevance_streak": 0,
        "briefing_hit_count": 0,
        "last_briefing_hit_at": None,
    }

    response = await client.patch(
        f"/api/v1/domains/{domain['id']}",
        json={"is_active": False},
    )
    assert response.status_code == 200

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["scheduled"] is False
    assert item["schedule_reason"] == "NO_ACTIVE_DOMAIN"
    assert item["bound_domain_count"] == 1
    assert item["active_bound_domain_count"] == 0

    response = await client.patch(
        f"/api/v1/domains/{domain['id']}",
        json={"is_active": True},
    )
    assert response.status_code == 200

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["scheduled"] is True


async def test_new_domain_has_root_node_and_graph_entry(
    client, app
) -> None:
    domain = await _create_domain(app, name="区块链")

    async with app.state.session_factory() as session:
        root = await session.scalar(
            select(Entity).where(
                Entity.domain_id == domain["id"],
                Entity.is_root.is_(True),
            )
        )
    assert root is not None
    assert root.name == "区块链"
    assert root.status == "VERIFIED"
    assert root.normalized_name == "区块链"

    response = await client.get(
        "/api/v1/graph", params={"domain_id": domain["id"]}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["domain_name"] == "区块链"
    assert len(data["nodes"]) == 1
    assert data["nodes"][0]["is_root"] is True
    assert data["edges"] == []


async def test_disabling_domain_skips_queued_processing(
    client, app
) -> None:
    domain = await _create_domain(app, name="Paused Domain")
    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_paused",
                source_kind="RSS_ATOM",
                title="Paused source",
                raw_content_hash="hash-paused",
                raw_excerpt="Paused content.",
            )
        )
        await session.flush()
        session.add(
            SourceDomainProcessing(
                evidence_source_id="src_paused",
                domain_id=domain["id"],
            )
        )
        await session.commit()

    response = await client.patch(
        f"/api/v1/domains/{domain['id']}",
        json={"is_active": False},
    )
    assert response.status_code == 200, response.text

    async with app.state.session_factory() as session:
        row = await session.get(
            SourceDomainProcessing, ("src_paused", domain["id"])
        )
    assert row is not None
    assert row.status == "SKIPPED"
    assert row.last_error == "领域已停用。"


async def test_delete_domain_keeps_shared_source_and_clears_ledger(
    client, app
) -> None:
    source = await _create_source(client)
    domain = await _create_domain(
        app, channel_ids=[source["id"]]
    )

    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_domain_delete",
                channel_id=source["id"],
                source_kind="RSS_ATOM",
                title="Domain delete test",
                raw_content_hash="hash-domain-delete",
                raw_excerpt="Evidence stays.",
            )
        )
        await session.flush()
        session.add(
            SourceDomainProcessing(
                evidence_source_id="src_domain_delete",
                domain_id=domain["id"],
            )
        )
        await session.commit()

    response = await client.delete(
        f"/api/v1/domains/{domain['id']}"
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["deleted"] is True
    assert result["deleted_subscription_count"] == 1
    assert result["deleted_processing_count"] == 1

    response = await client.get("/api/v1/domains")
    assert response.json()["data"]["items"] == []

    response = await client.get("/api/v1/data-sources")
    item = response.json()["data"]["items"][0]
    assert item["id"] == source["id"]
    assert item["bound_domain_count"] == 0
    assert item["scheduled"] is False

    assert await _count_rows(app, DomainSource) == 0
    assert await _count_rows(app, SourceDomainProcessing) == 0
    assert await _count_rows(app, Source) == 1


async def test_delete_domain_cascades_graph_and_cancels_work(
    client, app
) -> None:
    source = await _create_source(client)
    domain = await _create_domain(
        app,
        channel_ids=[source["id"]],
        enqueue_profile=True,
    )

    async with app.state.session_factory() as session:
        session.add(
            Source(
                id="src_domain_delete",
                channel_id=source["id"],
                source_kind="RSS_ATOM",
                title="Domain delete test",
                raw_content_hash="hash-domain-delete",
                raw_excerpt="Evidence stays.",
            )
        )
        await session.flush()
        session.add(
            SourceDomainProcessing(
                evidence_source_id="src_domain_delete",
                domain_id=domain["id"],
            )
        )
        session.add_all(
            [
                Entity(
                    id="ent_domain_delete",
                    domain_id=domain["id"],
                    name="Reinforcement Learning",
                    normalized_name="reinforcement learning",
                    entity_type="CONCEPT",
                ),
                Entity(
                    id="ent_domain_pending",
                    domain_id=domain["id"],
                    name="Pending Entity",
                    normalized_name="pending entity",
                    entity_type="CONCEPT",
                    status="PENDING_ADMISSION",
                ),
            ]
        )
        await session.flush()
        session.add(
            Relation(
                id="rel_domain_delete",
                domain_id=domain["id"],
                source_entity_id="ent_domain_delete",
                target_entity_id="ent_domain_delete",
                relation_type="DEPENDS_ON",
            )
        )
        await session.flush()
        session.add_all(
            [
                EvidenceLink(
                    id="ev_entity_delete",
                    target_type="ENTITY",
                    target_id="ent_domain_delete",
                    source_id="src_domain_delete",
                ),
                EvidenceLink(
                    id="ev_relation_delete",
                    target_type="RELATION",
                    target_id="rel_domain_delete",
                    source_id="src_domain_delete",
                ),
                Briefing(
                    id="brief_domain_delete",
                    domain_id=domain["id"],
                    briefing_date=date.today() - timedelta(days=1),
                    period_start=utcnow(),
                    period_end=utcnow(),
                    status="CLOSED",
                    title="Delete me",
                    content_json="{}",
                ),
                BackgroundJob(
                    id="job_domain_delete",
                    job_type="DOMAIN_ENRICHMENT",
                    status="RUNNING",
                    domain_id=domain["id"],
                ),
                AtlasSession(
                    id="sess_domain_delete", title="Delete domain"
                ),
            ]
        )
        await session.flush()
        session.add(
            AtlasAction(
                id="act_domain_delete",
                session_id="sess_domain_delete",
                action_type="DOMAIN_METADATA_EDIT",
                status="AWAITING_CONFIRMATION",
                input_json=json.dumps({"domain_id": domain["id"]}),
                result_json=json.dumps(
                    {"title": "领域元数据修改待确认"}
                ),
            )
        )
        await session.commit()

    response = await client.get(f"/api/v1/domains/{domain['id']}")
    detail = response.json()["data"]
    assert detail["entity_count"] == 2
    assert detail["relation_count"] == 1
    # Domain creation writes a source binding event, so the current live
    # edition already exists; the test adds one closed edition.
    assert detail["briefing_count"] == 2

    response = await client.delete(
        f"/api/v1/domains/{domain['id']}"
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["deleted"] is True
    assert result["deleted_entity_count"] == 3
    assert result["deleted_relation_count"] == 1
    assert result["deleted_evidence_link_count"] == 2
    assert result["deleted_briefing_count"] == 2
    assert result["deleted_subscription_count"] == 1
    assert result["deleted_processing_count"] == 1
    # Creating the domain queues a DOMAIN_PROFILE job; the test adds one
    # more RUNNING enrichment job. Both must be cancelled.
    assert result["cancelled_job_count"] == 2
    assert result["cancelled_action_count"] == 1

    assert await _count_rows(app, SeedDomain) == 0
    assert await _count_rows(app, Entity) == 0
    assert await _count_rows(app, Relation) == 0
    assert await _count_rows(app, EvidenceLink) == 0
    assert await _count_rows(app, Briefing) == 0
    assert await _count_rows(app, DomainSource) == 0
    assert await _count_rows(app, SourceDomainProcessing) == 0
    assert await _count_rows(app, Source) == 1

    async with app.state.session_factory() as session:
        job = await session.get(BackgroundJob, "job_domain_delete")
        action = await session.get(AtlasAction, "act_domain_delete")
    assert job is not None and job.status == "CANCELLED"
    assert action is not None and action.status == "CANCELLED"
    assert "领域已删除" in (action.result_json or "")


async def test_delete_domain_with_large_graph(client, app) -> None:
    domain = await _create_domain(app)

    async with app.state.session_factory() as session:
        session.add_all(
            [
                Entity(
                    id=f"ent_bulk_{index}",
                    domain_id=domain["id"],
                    name=f"Bulk Node {index}",
                    normalized_name=f"bulk node {index}",
                    entity_type="CONCEPT",
                )
                for index in range(300)
            ]
        )
        await session.flush()
        session.add_all(
            [
                Relation(
                    id=f"rel_bulk_{index}",
                    domain_id=domain["id"],
                    source_entity_id="ent_bulk_0",
                    target_entity_id=f"ent_bulk_{index}",
                    relation_type="RELATED_TO",
                )
                for index in range(300)
            ]
        )
        await session.commit()

    response = await client.delete(
        f"/api/v1/domains/{domain['id']}"
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["deleted_entity_count"] == 301
    assert result["deleted_relation_count"] == 300
    assert await _count_rows(app, Entity) == 0
    assert await _count_rows(app, Relation) == 0

    response = await client.get(f"/api/v1/domains/{domain['id']}")
    assert response.status_code == 404


def test_integrity_error_only_maps_name_uniqueness() -> None:
    name_conflict = IntegrityError(
        "INSERT INTO seed_domains ...",
        {},
        Exception("UNIQUE constraint failed: seed_domains.name"),
    )
    assert is_domain_name_conflict(name_conflict) is True

    unrelated = IntegrityError(
        "INSERT INTO seed_domains ...",
        {},
        Exception(
            "NOT NULL constraint failed: seed_domains.filter_weight"
        ),
    )
    assert is_domain_name_conflict(unrelated) is False


async def test_domain_source_coverage_matrix_reports_gaps(
    client, app
) -> None:
    official = await _create_source(
        client,
        name="OpenAI News",
        endpoint="https://openai.com/news/rss.xml",
    )
    code = await _create_source(
        client,
        name="Tool Releases",
        endpoint="https://github.com/acme/tool/releases.atom",
    )
    assert official["source_category"] == "OFFICIAL"
    assert code["source_category"] == "CODE"

    domain = await _create_domain(
        app,
        name="Agent Systems",
        channel_ids=[official["id"], code["id"]],
    )
    response = await client.patch(
        f"/api/v1/domains/{domain['id']}",
        json={
            "required_categories": [
                "OFFICIAL",
                "CODE",
                "MEDIA",
            ]
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["required_categories"] == [
        "OFFICIAL",
        "CODE",
        "MEDIA",
    ]
    coverage = data["source_coverage"]
    assert coverage["core_target"] == 15
    assert coverage["core_count"] == 2
    assert coverage["categories"]["OFFICIAL"]["active_count"] == 1
    assert coverage["categories"]["CODE"]["active_count"] == 1
    assert coverage["categories"]["MEDIA"]["status"] == "MISSING"
    assert coverage["gaps"] == ["MEDIA"]

    async with app.state.session_factory() as session:
        row = await session.get(SeedDomain, domain["id"])
        assert row is not None
        row.source_rejections_json = '["sug_rejected"]'
        await session.commit()

    response = await client.get(
        f"/api/v1/domains/{domain['id']}/source-coverage"
    )
    assert response.status_code == 200, response.text
    coverage = response.json()["data"]
    assert coverage["rejected_keys"] == ["sug_rejected"]
    assert coverage["rejected_count"] == 1
    assert coverage["gaps"] == ["MEDIA"]
