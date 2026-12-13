from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    Briefing,
    BriefingEntry,
    CandidateDomainPool,
    DataSource,
    DomainSource,
    Entity,
    SeedDomain,
    Source,
    SourceDomainStats,
)
from app.services.briefing_entries import purge_entries_by_target
from app.services.source_registry import write_binding_event

DOMAIN_ID = "dom_brief"
EMPTY_DOMAIN_ID = "dom_empty"


async def _seed_domain(
    app,
    domain_id: str = DOMAIN_ID,
    *,
    name: str = "AI Agents",
    keywords: list[str] | None = None,
) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=domain_id,
                name=name,
                keywords_json=json.dumps(
                    keywords if keywords is not None else ["agent"]
                ),
                is_active=True,
            )
        )
        await session.commit()


async def _seed_source(
    app,
    *,
    source_id: str = "src_brief",
    title: str = "New agent release",
    excerpt: str = "A new agent framework launched.",
    channel_id: str = "ds_brief",
    release_level: str | None = None,
) -> None:
    async with app.state.session_factory() as session:
        session.add(
            DataSource(
                id=channel_id,
                name="Primary Feed",
                adapter_type="RSS_ATOM",
                endpoint_or_query="https://example.com/feed.xml",
                adapter_config_json="{}",
                status="ACTIVE",
            )
        )
        await session.commit()
        session.add(
            Source(
                id=source_id,
                channel_id=channel_id,
                source_kind="RSS_ATOM",
                title=title,
                url="https://example.com/item",
                release_level=release_level,
                raw_content_hash=f"hash-{source_id}",
                raw_excerpt=excerpt,
                fetched_at=utcnow(),
            )
        )
        await session.commit()


async def _append_news(
    app,
    *,
    domain_id: str = DOMAIN_ID,
    source_id: str = "src_brief",
    channel_id: str = "ds_brief",
) -> BriefingEntry | None:
    service = app.state.briefing_entry_service
    async with app.state.session_factory() as session:
        domain = await session.get(SeedDomain, domain_id)
        source = await session.get(Source, source_id)
        data_source = await session.get(DataSource, channel_id)
        assert domain is not None
        assert source is not None
        entry = await service.append_news(
            session,
            domain=domain,
            source=source,
            data_source=data_source,
            occurred_at=source.fetched_at,
        )
        await session.commit()
        return entry


async def test_news_append_creates_live_edition_and_is_idempotent(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(app)

    first = await _append_news(app)
    second = await _append_news(app)
    assert first is not None and second is not None
    assert first.id == second.id

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["day"]
    assert payload["timezone"] == "Asia/Shanghai"
    briefing = payload["briefing"]
    assert briefing is not None
    assert briefing["status"] == "LIVE"
    assert briefing["entry_count"] == 1
    assert len(briefing["news_scan"]["items"]) == 1
    assert briefing["news_scan"]["factuality"] == "UNVERIFIED"
    assert "New agent release" in briefing["news_scan"]["items"][0]["text"]
    assert briefing["news_scan"]["items"][0]["kind"] == "NEWS"
    assert len(briefing["digest"]) == 1

    response = await client.get(
        f"/api/v1/briefings/{briefing['briefing_id']}/entries"
    )
    assert response.status_code == 200, response.text
    entries = response.json()["data"]["entries"]
    assert len(entries) == 1
    assert entries[0]["kind"] == "NEWS"
    assert entries[0]["status"] == "ACTIVE"


async def test_extraction_can_dismiss_prefiltered_news(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(app)
    await _append_news(app)

    service = app.state.briefing_entry_service
    async with app.state.session_factory() as session:
        await service.dismiss_news(
            session,
            domain_id=DOMAIN_ID,
            source_id="src_brief",
            reason="抽取判定与领域无关。",
        )
        await session.commit()

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing = response.json()["data"]["briefing"]
    assert briefing is not None
    assert briefing["news_scan"]["items"] == []
    entry = briefing["entries"][0]
    assert entry["status"] == "DISMISSED"
    assert entry["payload"]["dismissed_reason"]


async def test_news_prefilter_skips_unrelated_items(client, app) -> None:
    await _seed_domain(app, keywords=["quantum"])
    await _seed_source(app, title="A new agent release")

    entry = await _append_news(app)
    assert entry is None

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    assert response.status_code == 200
    assert response.json()["data"]["briefing"] is None


async def test_source_event_and_job_completion_create_system_entries(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(app)

    async with app.state.session_factory() as session:
        await write_binding_event(
            session,
            action="BIND",
            actor="WORKFLOW",
            reason="发现匹配信源。",
            domain_id=DOMAIN_ID,
            data_source_id="ds_brief",
        )
        await session.commit()

    async with app.state.session_factory() as session:
        session.add(
            BackgroundJob(
                id="job_brief",
                job_type="DOMAIN_REFRESH",
                status="PENDING",
                domain_id=DOMAIN_ID,
                input_json="{}",
                progress_json="{}",
            )
        )
        await session.commit()

    jobs = app.state.background_job_service
    await jobs.mark_running("job_brief")
    await jobs.complete(
        "job_brief",
        result={
            "raw_item_count": 5,
            "analysis_done": 3,
            "pending_entity_count": 2,
        },
        progress={"stage": "COMPLETED", "percent": 100},
        summary="完成。",
    )

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    assert response.json()["data"]["briefing"] is None

    response = await client.get(
        f"/api/v1/ops/content-changes?domain_id={DOMAIN_ID}&days=7"
    )
    changes = response.json()["data"]["changes"]
    texts = [
        item["text"] for item in changes if item["kind"] == "SYSTEM"
    ]
    assert any("信源变更" in text for text in texts)
    assert any("自动任务" in text for text in texts)
    assert all(item["kind"] == "SYSTEM" for item in changes)

    response = await client.get(
        f"/api/v1/ops/content-changes?domain_id={DOMAIN_ID}"
        "&kind=SYSTEM&days=7"
    )
    filtered = response.json()["data"]["changes"]
    assert filtered and all(
        item["kind"] == "SYSTEM" for item in filtered
    )

    response = await client.get(
        f"/api/v1/ops/content-changes?domain_id={DOMAIN_ID}"
        "&kind=NEWS&days=7"
    )
    assert response.status_code == 422


async def test_pending_confirmation_supersedes_and_moves_to_verified(
    client, app
) -> None:
    await _seed_domain(app)
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_pending",
                domain_id=DOMAIN_ID,
                name="GRPO",
                normalized_name="grpo",
                entity_type="TECHNIQUE",
                status="PENDING_ADMISSION",
            )
        )
        await session.commit()

    service = app.state.briefing_entry_service
    await service.reconcile()

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    assert response.json()["data"]["briefing"] is None

    response = await client.get(
        f"/api/v1/ops/content-changes?domain_id={DOMAIN_ID}&days=7"
    )
    changes = response.json()["data"]["changes"]
    assert len(changes) == 1
    assert changes[0]["kind"] == "PENDING"
    briefing_id = changes[0]["briefing_id"]

    async with app.state.session_factory() as session:
        entity = await session.get(Entity, "ent_pending")
        assert entity is not None
        entity.status = "VERIFIED"
        await session.commit()

    await service.reconcile()

    response = await client.get(
        f"/api/v1/briefings/{briefing_id}"
    )
    detail = response.json()["data"]
    assert len(detail["core_progress"]["items"]) == 1
    assert detail["tech_entry_count"] == 1
    assert detail["system_entry_count"] == 1
    entries = detail["entries"]
    by_kind = {entry["kind"]: entry for entry in entries}
    assert "PENDING" not in by_kind
    assert by_kind["VERIFIED_FACT"]["status"] == "ACTIVE"
    assert len(detail["digest"]) == 1
    assert (
        detail["digest"][0]["entry_id"]
        == by_kind["VERIFIED_FACT"]["entry_id"]
    )

    response = await client.get(
        f"/api/v1/ops/content-changes?domain_id={DOMAIN_ID}&days=7"
    )
    pending = [
        item
        for item in response.json()["data"]["changes"]
        if item["kind"] == "PENDING"
    ]
    assert len(pending) == 1
    assert pending[0]["status"] == "SUPERSEDED"


async def test_late_entry_goes_to_current_live_edition(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(app)
    yesterday = utcnow() - timedelta(days=1)
    async with app.state.session_factory() as session:
        source = await session.get(Source, "src_brief")
        assert source is not None
        source.fetched_at = yesterday
        await session.commit()

    entry = await _append_news(app)
    assert entry is not None
    payload = json.loads(entry.payload_json)
    assert payload["late_arrival"] is True

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing = response.json()["data"]["briefing"]
    assert briefing is not None
    assert briefing["briefing_date"] == app.state.briefing_query_service.today_iso()
    assert briefing["entries"][0]["payload"]["late_arrival"] is True


async def test_close_freezes_live_edition(client, app) -> None:
    await _seed_domain(app)
    await _seed_source(app)
    await _append_news(app)

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing_id = response.json()["data"]["briefing"]["briefing_id"]

    service = app.state.briefing_entry_service
    closed = await service.close_due_editions(
        now=utcnow() + timedelta(days=2)
    )
    assert closed == 1

    response = await client.get(
        f"/api/v1/briefings/{briefing_id}"
    )
    detail = response.json()["data"]
    assert detail["status"] == "CLOSED"
    assert detail["closed_at"] is not None
    assert detail["entries"][0]["status"] == "ACTIVE"


async def test_delete_removes_edition_and_entries(client, app) -> None:
    await _seed_domain(app)
    await _seed_source(app)
    await _append_news(app)

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing_id = response.json()["data"]["briefing"]["briefing_id"]

    response = await client.delete(
        f"/api/v1/briefings/{briefing_id}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["deleted"] is True

    response = await client.get(f"/api/v1/briefings/{briefing_id}")
    assert response.status_code == 404

    async with app.state.session_factory() as session:
        count = await session.scalar(
            select(func.count(BriefingEntry.id))
        )
    assert count == 0


async def test_list_latest_and_empty_domain(client, app) -> None:
    await _seed_domain(app)
    await _seed_domain(
        app, EMPTY_DOMAIN_ID, name="Empty Domain", keywords=[]
    )
    await _seed_source(app)
    await _append_news(app)

    response = await client.get(
        f"/api/v1/briefings?domain_id={DOMAIN_ID}"
    )
    items = response.json()["data"]["briefings"]
    assert len(items) == 1
    assert items[0]["status"] == "LIVE"
    assert items[0]["entry_count"] == 1

    response = await client.get(
        f"/api/v1/briefings/latest?domain_id={DOMAIN_ID}"
    )
    assert response.json()["data"]["briefing"] is not None

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={EMPTY_DOMAIN_ID}"
    )
    assert response.status_code == 200
    assert response.json()["data"]["briefing"] is None


async def test_briefing_entries_include_domain_accent_color(
    client, app
) -> None:
    await _seed_domain(app)
    async with app.state.session_factory() as session:
        domain = await session.get(SeedDomain, DOMAIN_ID)
        assert domain is not None
        domain.accent_color = "#D9480F"
        await session.commit()

    await _seed_source(app)
    await _append_news(app)

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    assert response.status_code == 200, response.text
    entry = response.json()["data"]["briefing"]["entries"][0]
    assert entry["accent_color"] == "#D9480F"
    assert entry["subject_domain_name"] == "AI Agents"

    response = await client.get("/api/v1/domains")
    assert response.status_code == 200, response.text
    domain_payload = next(
        item
        for item in response.json()["data"]["items"]
        if item["id"] == DOMAIN_ID
    )
    assert domain_payload["accent_color"] == "#D9480F"


async def test_candidate_delete_purges_briefing_entries(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(app)
    await _append_news(app)

    candidate_id = "cand_purge"
    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id=candidate_id,
                candidate_name="Edge Inference",
                normalized_key="edge inference",
                accent_color="#2B8A3E",
            )
        )
        await session.commit()

    service = app.state.briefing_entry_service
    async with app.state.session_factory() as session:
        await service.append_in_session(
            session,
            DOMAIN_ID,
            kind="CANDIDATE",
            text="Candidate domain appeared.",
            dedupe_key=f"candidate:{candidate_id}",
            citation=f"candidate:{candidate_id}",
            citation_entry={
                "label": "Edge Inference",
                "kind": "candidate",
                "secondary": "B",
            },
            target_type="CANDIDATE",
            target_id=candidate_id,
            title="Edge Inference",
            payload={"recommendation_level": "B"},
        )
        await session.commit()

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    entries = response.json()["data"]["briefing"]["entries"]
    candidate_entry = next(
        entry for entry in entries if entry["kind"] == "CANDIDATE"
    )
    assert candidate_entry["accent_color"] == "#2B8A3E"
    assert candidate_entry["subject_domain_name"] == "Edge Inference"

    response = await client.delete(
        f"/api/v1/evolution/candidates/{candidate_id}"
    )
    assert response.status_code == 200, response.text

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing = response.json()["data"]["briefing"]
    assert briefing is not None
    kinds = [entry["kind"] for entry in briefing["entries"]]
    assert "CANDIDATE" not in kinds
    assert "NEWS" in kinds
    assert f"candidate:{candidate_id}" not in briefing[
        "citation_index"
    ]


async def test_seed_domain_delete_purges_cross_domain_candidate_entries(
    client, app
) -> None:
    await _seed_domain(app)
    other_domain_id = "dom_other"
    await _seed_domain(
        app, other_domain_id, name="Other Domain", keywords=["other"]
    )

    candidate_id = "cand_promoted_purge"
    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id=candidate_id,
                candidate_name="Promoted Candidate",
                normalized_key="promoted candidate",
                status="PROMOTED",
                accent_color="#E67700",
                promoted_domain_id=DOMAIN_ID,
            )
        )
        await session.commit()

    service = app.state.briefing_entry_service
    async with app.state.session_factory() as session:
        await service.append_in_session(
            session,
            other_domain_id,
            kind="NEWS",
            text="Other domain news.",
            dedupe_key="news:other",
            target_type="SOURCE",
            target_id="src_other",
        )
        await service.append_in_session(
            session,
            other_domain_id,
            kind="CANDIDATE",
            text="Promoted candidate appeared.",
            dedupe_key=f"candidate:{candidate_id}",
            citation=f"candidate:{candidate_id}",
            citation_entry={
                "label": "Promoted Candidate",
                "kind": "candidate",
            },
            target_type="CANDIDATE",
            target_id=candidate_id,
        )
        await session.commit()

    response = await client.delete(f"/api/v1/domains/{DOMAIN_ID}")
    assert response.status_code == 200, response.text

    response = await client.get(
        f"/api/v1/briefings/current?domain_id={other_domain_id}"
    )
    briefing = response.json()["data"]["briefing"]
    assert briefing is not None
    assert all(
        entry["kind"] != "CANDIDATE"
        for entry in briefing["entries"]
    )
    assert "NEWS" in [entry["kind"] for entry in briefing["entries"]]

    async with app.state.session_factory() as session:
        assert await session.get(
            CandidateDomainPool, candidate_id
        ) is None


async def test_purge_entries_rewrites_closed_edition(
    client, app
) -> None:
    await _seed_domain(app)
    yesterday = utcnow() - timedelta(days=1)
    candidate_id = "cand_closed"

    async with app.state.session_factory() as session:
        session.add(
            Briefing(
                id="brf_closed_purge",
                domain_id=DOMAIN_ID,
                briefing_date=yesterday.date(),
                period_start=yesterday,
                period_end=yesterday,
                status="CLOSED",
                title="Closed edition",
                digest_json=json.dumps(
                    [
                        {
                            "entry_id": "be_candidate",
                            "kind": "CANDIDATE",
                            "text": "Candidate",
                            "domain_id": DOMAIN_ID,
                            "evidence_count": 1,
                        }
                    ]
                ),
                citation_index_json=json.dumps(
                    {
                        "candidate:cand_closed": {
                            "label": "Candidate",
                            "kind": "candidate",
                        },
                        "source:news": {
                            "label": "News",
                            "kind": "source",
                        },
                    }
                ),
            )
        )
        session.add_all(
            [
                BriefingEntry(
                    id="be_candidate",
                    briefing_id="brf_closed_purge",
                    seq=1,
                    kind="CANDIDATE",
                    factuality="CANDIDATE",
                    text="Candidate",
                    citation="candidate:cand_closed",
                    target_type="CANDIDATE",
                    target_id=candidate_id,
                    occurred_at=yesterday,
                    created_at=yesterday,
                    dedupe_key="candidate:cand_closed",
                    status="ACTIVE",
                    payload_json="{}",
                ),
                BriefingEntry(
                    id="be_news",
                    briefing_id="brf_closed_purge",
                    seq=2,
                    kind="NEWS",
                    factuality="UNVERIFIED",
                    text="News",
                    citation="source:news",
                    target_type="SOURCE",
                    target_id="src_news",
                    occurred_at=yesterday,
                    created_at=yesterday,
                    dedupe_key="news:src_news",
                    status="ACTIVE",
                    payload_json="{}",
                ),
            ]
        )
        await session.commit()

        deleted = await purge_entries_by_target(
            session,
            target_type="CANDIDATE",
            target_ids=[candidate_id],
        )
        await session.commit()
        assert deleted == 1

        rows = list(
            (
                await session.scalars(
                    select(BriefingEntry).where(
                        BriefingEntry.briefing_id
                        == "brf_closed_purge"
                    )
                )
            ).all()
        )
        assert [entry.id for entry in rows] == ["be_news"]

        briefing = await session.get(Briefing, "brf_closed_purge")
        assert briefing is not None
        assert "candidate:cand_closed" not in json.loads(
            briefing.citation_index_json
        )
        assert "source:news" in json.loads(
            briefing.citation_index_json
        )
        digest = json.loads(briefing.digest_json)
        assert all(
            item["entry_id"] != "be_candidate" for item in digest
        )
        meta = json.loads(briefing.meta_json)
        assert meta["entry_count"] == 1
        assert meta["counts"].get("NEWS") == 1
        assert "CANDIDATE" not in meta["counts"]


async def test_legacy_content_json_fallback(client, app) -> None:
    await _seed_domain(app)
    yesterday = utcnow() - timedelta(days=1)
    async with app.state.session_factory() as session:
        session.add(
            Briefing(
                id="brf_legacy",
                domain_id=DOMAIN_ID,
                briefing_date=yesterday.date(),
                period_start=yesterday,
                period_end=yesterday,
                status="CLOSED",
                title="旧版简报",
                digest_json="[]",
                content_json=json.dumps(
                    {
                        "digest": [
                            {
                                "text": "旧版摘要",
                                "domain_id": DOMAIN_ID,
                                "evidence_count": 1,
                            }
                        ],
                        "core_progress": {
                            "title": "核心进展",
                            "summary": "",
                            "factuality": "VERIFIED",
                            "items": [
                                {
                                    "text": "旧版事实条目",
                                    "citation": "entity:ent_old",
                                }
                            ],
                            "citations": ["entity:ent_old"],
                        },
                    },
                    ensure_ascii=False,
                ),
            )
        )
        await session.commit()

    response = await client.get(
        "/api/v1/briefings/brf_legacy"
    )
    detail = response.json()["data"]
    assert detail["digest"][0]["text"] == "旧版摘要"
    assert detail["core_progress"]["items"][0]["text"] == "旧版事实条目"


async def test_briefing_endpoints_not_found_and_cursor_validation(
    client, app
) -> None:
    response = await client.get("/api/v1/briefings/brf_missing")
    assert response.status_code == 404

    response = await client.get(
        "/api/v1/briefings/brf_missing/entries"
    )
    assert response.status_code == 404

    response = await client.get(
        "/api/v1/briefings/brf_missing?after_seq=-1"
    )
    assert response.status_code == 422


async def test_news_scan_filters_patch_releases_but_entries_keep_them(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(
        app,
        title="Agent v1.2.3",
        excerpt="A new agent patch release.",
        release_level="PATCH",
    )
    entry = await _append_news(app)
    assert entry is not None
    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing = response.json()["data"]["briefing"]
    assert briefing["news_scan"]["items"] == []
    assert briefing["entry_count"] == 1
    response = await client.get(
        f"/api/v1/briefings/{briefing['briefing_id']}/entries"
    )
    entries = response.json()["data"]["entries"]
    assert len(entries) == 1
    assert entries[0]["payload"]["release_level"] == "PATCH"

    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "max_sources_per_domain": 15,
                "news_scan_include_patch": True,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": False,
            }
        },
    )
    assert response.status_code == 200, response.text
    response = await client.get(
        f"/api/v1/briefings/current?domain_id={DOMAIN_ID}"
    )
    briefing = response.json()["data"]["briefing"]
    assert len(briefing["news_scan"]["items"]) == 1


async def test_news_entry_records_briefing_hit_once(
    client, app
) -> None:
    await _seed_domain(app)
    await _seed_source(app)
    async with app.state.session_factory() as session:
        session.add(
            DomainSource(
                domain_id=DOMAIN_ID,
                data_source_id="ds_brief",
            )
        )
        await session.commit()

    first = await _append_news(app)
    second = await _append_news(app)
    assert first is not None
    assert second is not None

    async with app.state.session_factory() as session:
        stats = await session.get(
            SourceDomainStats, (DOMAIN_ID, "ds_brief")
        )
        assert stats is not None
        assert stats.briefing_hit_count == 1
        binding = await session.get(
            DomainSource, (DOMAIN_ID, "ds_brief")
        )
        assert binding is not None
        assert binding.briefing_hit_count == 1
        assert binding.last_briefing_hit_at is not None
