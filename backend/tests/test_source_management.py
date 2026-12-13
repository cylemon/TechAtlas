from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import select

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    DataSource,
    DomainSource,
    ProposalJudgment,
    SeedDomain,
    Source,
    SourceBindingEvent,
    SourceDomainProcessing,
)


def _candidate(
    *,
    candidate_id: str = "cand_source",
    source_need: dict | None = None,
    plan: dict | None = None,
    source_plan_status: str = "PENDING",
) -> CandidateDomainPool:
    need = source_need or {
        "domain_name": "Graph Retrieval",
        "definition": "图结构检索。",
        "keywords": ["Graph Retrieval", "Knowledge Graph"],
        "preferred_adapters": ["ARXIV"],
        "query_hints": ["Graph Retrieval"],
    }
    return CandidateDomainPool(
        id=candidate_id,
        candidate_name="Graph Retrieval",
        normalized_key=f"graphretrieval{candidate_id}",
        origins_json='["CONVERSATION"]',
        description="研究图结构组织与检索知识。",
        aliases_json='["图检索"]',
        scope_includes_json='["GraphRAG"]',
        scope_excludes_json='["纯向量检索"]',
        keywords_json='["Graph Retrieval", "Knowledge Graph"]',
        core_questions_json=json.dumps(
            ["图结构如何提升检索？", "如何评测图检索？", "如何结合向量？"],
            ensure_ascii=False,
        ),
        admission_json='{"decision": "DOMAIN"}',
        validation_json='{"hard_errors": [], "user_edited_fields": [], "ready": true}',
        source_need_json=json.dumps(need, ensure_ascii=False),
        source_plan_json=json.dumps(
            plan or {"items": [], "status": "PENDING"},
            ensure_ascii=False,
        ),
        source_plan_status=source_plan_status,
    )


def _domain(
    *,
    domain_id: str = "dom_source",
    keywords: list[str] | None = None,
    required_categories: list[str] | None = None,
) -> SeedDomain:
    extra = (
        {
            "required_categories_json": json.dumps(
                required_categories, ensure_ascii=False
            )
        }
        if required_categories is not None
        else {}
    )
    return SeedDomain(
        id=domain_id,
        name="Graph Retrieval",
        normalized_name=f"graphretrieval{domain_id}",
        description="图结构检索领域。",
        keywords_json=json.dumps(
            keywords or ["Graph Retrieval", "Knowledge Graph"],
            ensure_ascii=False,
        ),
        core_questions_json="[]",
        aliases_json="[]",
        scope_includes_json="[]",
        scope_excludes_json="[]",
        onboarding_status="PENDING_SOURCES",
        is_active=True,
        **extra,
    )


async def _fake_fetch(adapter_type, endpoint, config, limit):
    return [
        {
            "title": f"Graph Retrieval paper {index}",
            "raw_excerpt": "Knowledge graph retrieval improves reasoning.",
            "published_at": None,
        }
        for index in range(limit)
    ]


async def test_candidate_source_discovery_writes_plan(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(_candidate())
        await session.commit()

    response = await client.post(
        "/api/v1/evolution/candidates/cand_source/source-review"
    )
    assert response.status_code == 200, response.text
    job_id = response.json()["data"]["job_id"]

    assert await service.run_job(job_id) == "COMPLETED"
    response = await client.get(
        "/api/v1/evolution/candidates/cand_source"
    )
    candidate = response.json()["data"]
    assert candidate["source_plan_status"] == "READY"
    items = candidate["source_plan"]["items"]
    assert len(items) >= 1
    assert items[0]["mode"] == "NEW"
    assert items[0]["origin"] == "WORKFLOW"
    assert items[0]["adapter_type"] == "ARXIV"
    assert items[0]["validation_status"] == "VALID"
    assert items[0]["suggestion_id"].startswith("sug_")
    assert items[0]["quality_score"] >= 0.6


async def test_rejected_candidate_source_is_not_readded(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(_candidate())
        await session.commit()

    response = await client.post(
        "/api/v1/evolution/candidates/cand_source/source-review"
    )
    job_id = response.json()["data"]["job_id"]
    await service.run_job(job_id)
    response = await client.get(
        "/api/v1/evolution/candidates/cand_source"
    )
    items = response.json()["data"]["source_plan"]["items"]
    suggestion_ids = [
        item["suggestion_id"]
        for item in items
        if item.get("suggestion_id")
    ]
    assert suggestion_ids

    response = await client.patch(
        "/api/v1/evolution/candidates/cand_source",
        json={
            "source_plan": {
                "items": [],
                "status": "NO_MATCH",
                "rationale": "用户拒绝该建议。",
            },
            "user_rejected_source_ids": suggestion_ids,
        },
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["data"]["source_plan_status"] == "NO_MATCH"
    )

    response = await client.post(
        "/api/v1/evolution/candidates/cand_source/source-review"
    )
    job_id = response.json()["data"]["job_id"]
    await service.run_job(job_id)
    response = await client.get(
        "/api/v1/evolution/candidates/cand_source"
    )
    candidate = response.json()["data"]
    assert candidate["source_plan"]["items"] == []
    assert candidate["source_plan_status"] == "NO_MATCH"


async def test_user_selected_candidate_source_is_preserved(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        source = DataSource(
            id="ds_existing",
            name="Graph Retrieval RSS",
            adapter_type="RSS_ATOM",
            endpoint_or_query="https://example.test/graph.xml",
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="USER",
            validation_status="VALID",
            quality_score=0.8,
        )
        session.add(source)
        plan = {
            "items": [
                {
                    "mode": "EXISTING",
                    "existing_source_id": source.id,
                    "origin": "USER",
                    "name": source.name,
                    "adapter_type": source.adapter_type,
                    "endpoint_or_query": source.endpoint_or_query,
                    "adapter_config": {},
                    "fetch_interval_sec": 21600,
                    "rationale": "用户选择。",
                    "validation_status": "VALID",
                }
            ],
            "status": "READY",
        }
        session.add(
            _candidate(
                source_plan_status="READY",
                plan=plan,
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/evolution/candidates/cand_source/source-review"
    )
    job_id = response.json()["data"]["job_id"]
    await service.run_job(job_id)
    response = await client.get(
        "/api/v1/evolution/candidates/cand_source"
    )
    items = response.json()["data"]["source_plan"]["items"]
    user_items = [
        item for item in items if item.get("origin") == "USER"
    ]
    assert len(user_items) == 1
    assert user_items[0]["existing_source_id"] == "ds_existing"
    assert len(items) >= 2


async def test_domain_source_discovery_binds_agent_source(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(_domain())
        await session.commit()

    response = await client.post(
        "/api/v1/domains/dom_source/source-review"
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["job_type"] == "SOURCE_DISCOVERY"
    assert await service.run_job(payload["job_id"]) == "COMPLETED"

    response = await client.get("/api/v1/domains/dom_source")
    domain = response.json()["data"]
    assert domain["onboarding_status"] == "READY"
    assert domain["channel_count"] >= 1
    assert all(
        channel["bound_by"] == "WORKFLOW"
        and channel["auto_managed"] is True
        for channel in domain["channels"]
    )
    assert domain["source_job"]["job_type"] == "SOURCE_DISCOVERY"

    async with app.state.session_factory() as session:
        source = (
            await session.execute(
                select(DataSource).where(
                    DataSource.created_by == "WORKFLOW"
                )
            )
        ).scalars().first()
        assert source is not None
        events = (
            await session.execute(
                select(SourceBindingEvent)
                .where(SourceBindingEvent.domain_id == "dom_source")
                .order_by(SourceBindingEvent.created_at)
            )
        ).scalars().all()
        assert {event.action for event in events} == {
            "CREATE",
            "BIND",
        }
    response = await client.get(
        "/api/v1/domains/dom_source/source-events"
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["data"]["items"]) >= 2


async def test_promotion_without_sources_enqueues_domain_discovery(
    client, app
):
    async with app.state.session_factory() as session:
        session.add(
            ProposalJudgment(
                id="pj_cand_promote",
                proposal_kind="DOMAIN",
                origin="CONVERSATION",
                trust_mode="DECLARED",
                normalized_key="graphretrievalcand_promote",
                proposed_name="Graph Retrieval",
                status="ACCEPTED",
                verdict="DOMAIN",
                pending_item_id="cand_promote",
                validation_json=(
                    '{"ready": true, "hard_errors": []}'
                ),
            )
        )
        candidate = _candidate(
            candidate_id="cand_promote",
            source_plan_status="NO_MATCH",
            plan={"items": [], "status": "NO_MATCH"},
        )
        candidate.status = "PENDING_CONFIRMATION"
        candidate.judgment_id = "pj_cand_promote"
        session.add(candidate)
        await session.commit()

    response = await client.post(
        "/api/v1/evolution/candidates/cand_promote/promote",
        json={"create_active": True},
    )
    assert response.status_code == 200, response.text
    domain_id = response.json()["data"]["promoted_domain_id"]
    async with app.state.session_factory() as session:
        job = (
            await session.execute(
                select(BackgroundJob).where(
                    BackgroundJob.domain_id == domain_id,
                    BackgroundJob.job_type == "SOURCE_DISCOVERY",
                )
            )
        ).scalars().first()
        assert job is not None
        assert job.status == "PENDING"


async def test_audit_unbinds_low_yield_agent_source_after_replacement(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(_domain(domain_id="dom_audit"))
        source = DataSource(
            id="ds_low",
            name="Low Yield",
            adapter_type="ARXIV",
            endpoint_or_query='all:"low yield"',
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="WORKFLOW",
            auto_managed=True,
            validation_status="VALID",
        )
        session.add(source)
        session.add(
            DomainSource(
                domain_id="dom_audit",
                data_source_id=source.id,
                bound_by="WORKFLOW",
                auto_managed=True,
                # Outside the default 45-day cold-start window.
                created_at=utcnow() - timedelta(days=60),
            )
        )
        await session.flush()
        for index in range(20):
            evidence = Source(
                id=f"src_low_{index}",
                channel_id=source.id,
                source_kind="ARXIV",
                external_id=f"low-{index}",
                title=f"Unrelated {index}",
                raw_content_hash=f"hash-{index}",
                raw_excerpt="unrelated content",
                fetched_at=utcnow(),
            )
            session.add(evidence)
            await session.flush()
            session.add(
                SourceDomainProcessing(
                    evidence_source_id=evidence.id,
                    domain_id="dom_audit",
                    status="SKIPPED",
                    updated_at=utcnow() + timedelta(seconds=index),
                )
            )
        await session.commit()

    response = await client.post(
        "/api/v1/domains/dom_audit/source-review"
    )
    payload = response.json()["data"]
    assert payload["job_type"] == "SOURCE_AUDIT"
    assert await service.run_job(payload["job_id"]) == "COMPLETED"

    async with app.state.session_factory() as session:
        old_binding = await session.get(
            DomainSource, ("dom_audit", "ds_low")
        )
        assert old_binding is None
        old = await session.get(DataSource, "ds_low")
        assert old is not None
        assert old.retired_at is not None
        bindings = (
            await session.execute(
                select(DomainSource).where(
                    DomainSource.domain_id == "dom_audit"
                )
            )
        ).scalars().all()
        assert len(bindings) >= 1
        assert all(
            binding.data_source_id != "ds_low"
            for binding in bindings
        )


async def test_audit_protects_user_binding_and_pauses_failing_agent_source(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(_domain(domain_id="dom_user_audit"))
        user_source = DataSource(
            id="ds_user",
            name="User source",
            adapter_type="RSS_ATOM",
            endpoint_or_query="https://example.test/user.xml",
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="USER",
            auto_managed=False,
            validation_status="VALID",
        )
        failing = DataSource(
            id="ds_failing",
            name="Failing agent source",
            adapter_type="ARXIV",
            endpoint_or_query='all:"failing"',
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="WORKFLOW",
            auto_managed=True,
            validation_status="VALID",
            consecutive_failures=3,
        )
        session.add_all([user_source, failing])
        session.add_all(
            [
                DomainSource(
                    domain_id="dom_user_audit",
                    data_source_id=user_source.id,
                    bound_by="USER",
                    auto_managed=False,
                ),
                DomainSource(
                    domain_id="dom_user_audit",
                    data_source_id=failing.id,
                    bound_by="WORKFLOW",
                    auto_managed=True,
                ),
            ]
        )
        await session.commit()

    response = await client.post(
        "/api/v1/domains/dom_user_audit/source-review"
    )
    payload = response.json()["data"]
    assert await service.run_job(payload["job_id"]) == "COMPLETED"

    async with app.state.session_factory() as session:
        assert (
            await session.get(
                DomainSource, ("dom_user_audit", "ds_user")
            )
            is not None
        )
        failing = await session.get(DataSource, "ds_failing")
        assert failing is not None
        assert failing.status == "PAUSED"


async def test_charter_edit_marks_source_plan_stale(client, app):
    async with app.state.session_factory() as session:
        session.add(
            _candidate(
                source_plan_status="READY",
                plan={
                    "items": [],
                    "status": "READY",
                    "rationale": "已有方案。",
                },
            )
        )
        await session.commit()

    response = await client.patch(
        "/api/v1/evolution/candidates/cand_source",
        json={"keywords": ["Graph Retrieval", "GraphRAG"]},
    )
    assert response.status_code == 200, response.text
    candidate = response.json()["data"]
    assert candidate["source_plan_status"] == "STALE"
    assert candidate["source_plan"]["status"] == "STALE"


async def test_search_api_discovery_is_flag_gated(
    client, app
):
    class FakeSearch:
        def __init__(self) -> None:
            self.calls = 0

        async def search(self, *, query, max_results):
            self.calls += 1
            return {
                "provider": "TAVILY",
                "degraded": False,
                "items": [
                    {
                        "title": "Graph Retrieval Blog",
                        "url": "https://example.test/feed.xml",
                    }
                ],
                "latency_ms": 1,
            }

    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    search = FakeSearch()
    service._search_tools = search

    async def allow_url(_url: str) -> bool:
        return True

    service._url_checker = allow_url
    async with app.state.session_factory() as session:
        session.add(_candidate())
        await session.commit()

    response = await client.post(
        "/api/v1/evolution/candidates/cand_source/source-review"
    )
    await service.run_job(response.json()["data"]["job_id"])
    assert search.calls == 0

    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "max_sources_per_domain": 8,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": True,
            }
        },
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        "/api/v1/evolution/candidates/cand_source/source-review"
    )
    await service.run_job(response.json()["data"]["job_id"])
    assert search.calls == 1
    response = await client.get(
        "/api/v1/evolution/candidates/cand_source"
    )
    adapters = {
        item["adapter_type"]
        for item in response.json()["data"]["source_plan"]["items"]
    }
    assert "RSS_ATOM" in adapters


async def test_binding_events_are_recorded_for_manual_source(
    client, app
):
    response = await client.post(
        "/api/v1/data-sources",
        json={
            "name": "Manual RSS",
            "adapter_type": "RSS_ATOM",
            "endpoint_or_query": "https://example.test/manual.xml",
            "adapter_config": {},
        },
    )
    assert response.status_code == 200, response.text
    source_id = response.json()["data"]["id"]
    response = await client.get(
        f"/api/v1/data-sources/{source_id}/binding-events"
    )
    assert response.status_code == 200, response.text
    events = response.json()["data"]["items"]
    assert events[0]["action"] == "CREATE"
    assert events[0]["actor"] == "USER"


async def test_processing_outcome_updates_binding_metrics(
    client, app
):
    from app.services.source_registry import (
        record_processing_outcome,
    )

    async with app.state.session_factory() as session:
        session.add(_domain(domain_id="dom_metrics"))
        source = DataSource(
            id="ds_metrics",
            name="Metrics",
            adapter_type="ARXIV",
            endpoint_or_query='all:"metrics"',
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="WORKFLOW",
            auto_managed=True,
        )
        session.add(source)
        session.add(
            DomainSource(
                domain_id="dom_metrics",
                data_source_id=source.id,
                bound_by="WORKFLOW",
                auto_managed=True,
            )
        )
        evidence = Source(
            id="src_metrics",
            channel_id=source.id,
            source_kind="ARXIV",
            external_id="metrics-1",
            title="Graph Retrieval",
            raw_content_hash="metrics-hash",
            raw_excerpt="Graph Retrieval",
        )
        session.add(evidence)
        await session.commit()
        await record_processing_outcome(
            session,
            evidence_source_id=evidence.id,
            domain_id="dom_metrics",
            status="DONE",
            now=utcnow(),
        )
        await session.commit()
        binding = await session.get(
            DomainSource, ("dom_metrics", "ds_metrics")
        )
        assert binding is not None
        assert binding.relevant_item_count == 1
        assert binding.zero_relevance_streak == 0
        assert binding.coverage_status == "GOOD"
        assert binding.last_relevant_at is not None


async def test_source_config_patch_persists(client):
    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 10,
                "no_relevant_days": 30,
                "max_sources_per_domain": 5,
                "max_new_sources_per_day": 2,
                "max_audits_per_day": 5,
                "audit_interval_hours": 6,
                "discovery_search_api_enabled": True,
            }
        },
    )
    assert response.status_code == 200, response.text
    source = response.json()["data"]["source"]
    assert source["zero_relevance_unbind_threshold"] == 10
    assert source["max_audits_per_day"] == 5
    assert source["discovery_search_api_enabled"] is True


async def test_agent_url_checker_rejects_private_hosts():
    from app.workflows.source_management import _default_url_checker

    assert not await _default_url_checker(
        "http://127.0.0.1/feed.xml"
    )
    assert not await _default_url_checker(
        "http://localhost/feed.xml"
    )
    assert not await _default_url_checker(
        "http://10.0.0.2/feed.xml"
    )


async def _seed_audit_domain(app, suffix: str) -> str:
    domain_id = f"dom_audit_cap_{suffix}"
    source_id = f"ds_audit_cap_{suffix}"
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=domain_id,
                name=f"Audit Cap {suffix}",
                normalized_name=f"auditcap{suffix}",
                description="审计配额测试。",
                keywords_json="[]",
                core_questions_json="[]",
                aliases_json="[]",
                scope_includes_json="[]",
                scope_excludes_json="[]",
                onboarding_status="READY",
                is_active=True,
            )
        )
        session.add(
            DataSource(
                id=source_id,
                name=f"Audit Cap Source {suffix}",
                adapter_type="RSS_ATOM",
                endpoint_or_query=(
                    f"https://example.com/audit-{suffix}.xml"
                ),
                adapter_config_json="{}",
                status="ACTIVE",
                created_by="USER",
                auto_managed=False,
            )
        )
        await session.flush()
        session.add(
            DomainSource(
                domain_id=domain_id,
                data_source_id=source_id,
                bound_by="USER",
                auto_managed=False,
            )
        )
        await session.commit()
    return domain_id


def _source_config_payload(**overrides) -> dict:
    payload = {
        "zero_relevance_unbind_threshold": 20,
        "no_relevant_days": 90,
        "max_sources_per_domain": 8,
        "max_new_sources_per_day": 10,
        "max_audits_per_day": 12,
        "audit_interval_hours": 24,
        "discovery_search_api_enabled": False,
    }
    payload.update(overrides)
    return {"source": payload}


async def test_scheduled_audits_respect_daily_quota(client, app):
    await _seed_audit_domain(app, "one")
    second = await _seed_audit_domain(app, "two")
    response = await client.patch(
        "/api/v1/configs",
        json=_source_config_payload(max_audits_per_day=1),
    )
    assert response.status_code == 200, response.text
    service = app.state.source_management_service

    assert await service._scan_domain_audits() == 1
    async with app.state.session_factory() as session:
        jobs = (
            (
                await session.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.job_type == "SOURCE_AUDIT"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(jobs) == 1

    assert await service._scan_domain_audits() == 0

    # Manual review bypasses the scheduled daily quota.
    response = await client.post(
        f"/api/v1/domains/{second}/source-review"
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["job_type"] == "SOURCE_AUDIT"


async def test_zero_daily_audit_quota_disables_scheduled_audits(
    client, app
):
    await _seed_audit_domain(app, "zero")
    response = await client.patch(
        "/api/v1/configs",
        json=_source_config_payload(max_audits_per_day=0),
    )
    assert response.status_code == 200, response.text

    assert await app.state.source_management_service._scan_domain_audits() == 0


async def test_domain_discovery_matches_missing_community_category(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(
            _domain(
                domain_id="dom_category",
                required_categories=["ACADEMIC", "COMMUNITY"],
            )
        )
        session.add(
            DataSource(
                id="ds_community",
                name="Hacker News",
                adapter_type="RSS_ATOM",
                endpoint_or_query=(
                    "https://hnrss.org/frontpage?points=100"
                ),
                adapter_config_json="{}",
                status="ACTIVE",
                created_by="USER",
                validation_status="VALID",
                quality_score=0.8,
                source_category="COMMUNITY",
                authority_tier="NORMAL",
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/domains/dom_category/source-review"
    )
    payload = response.json()["data"]
    assert await service.run_job(payload["job_id"]) == "COMPLETED"

    response = await client.get("/api/v1/domains/dom_category")
    domain = response.json()["data"]
    categories = {
        channel["source_category"]
        for channel in domain["channels"]
    }
    assert "COMMUNITY" in categories
    assert "ACADEMIC" in categories
    result = domain["source_job"]["result"]
    assert result["coverage"]["missing_categories"] == []


async def test_domain_discovery_adds_missing_official_category(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(
            _domain(
                domain_id="dom_official",
                required_categories=["OFFICIAL"],
            )
        )
        session.add(
            DataSource(
                id="ds_official",
                name="OpenAI News",
                adapter_type="RSS_ATOM",
                endpoint_or_query="https://openai.com/news/rss.xml",
                adapter_config_json="{}",
                status="ACTIVE",
                created_by="USER",
                validation_status="VALID",
                quality_score=0.8,
                source_category="OFFICIAL",
                authority_tier="PRIMARY",
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/domains/dom_official/source-review"
    )
    payload = response.json()["data"]
    assert await service.run_job(payload["job_id"]) == "COMPLETED"

    response = await client.get("/api/v1/domains/dom_official")
    domain = response.json()["data"]
    categories = {
        channel["source_category"]
        for channel in domain["channels"]
    }
    assert "OFFICIAL" in categories


async def test_category_cap_limits_core_sources(client, app):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(
            _domain(
                domain_id="dom_cap",
                required_categories=["ACADEMIC"],
            )
        )
        for index in range(2):
            session.add(
                DataSource(
                    id=f"ds_cap_{index}",
                    name=f"Graph Retrieval Journal {index}",
                    adapter_type="ARXIV",
                    endpoint_or_query=f'all:"graph {index}"',
                    adapter_config_json="{}",
                    status="ACTIVE",
                    created_by="USER",
                    validation_status="VALID",
                    quality_score=0.8,
                    source_category="ACADEMIC",
                    authority_tier="PRIMARY",
                )
            )
        await session.commit()

    response = await client.patch(
        "/api/v1/configs",
        json=_source_config_payload(max_sources_per_category=1),
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        "/api/v1/domains/dom_cap/source-review"
    )
    payload = response.json()["data"]
    assert await service.run_job(payload["job_id"]) == "COMPLETED"
    response = await client.get("/api/v1/domains/dom_cap")
    domain = response.json()["data"]
    result = domain["source_job"]["result"]
    assert result["bound_count"] == 1
    assert any(
        item["reason"] == "MAX_CATEGORY_REACHED"
        for item in result["skipped"]
    )


async def test_audit_keeps_cold_start_and_briefing_hit_bindings(
    client, app
):
    service = app.state.source_management_service
    service._provider_router = None
    service._fetch_source = _fake_fetch
    async with app.state.session_factory() as session:
        session.add(
            _domain(
                domain_id="dom_protected",
                required_categories=["ACADEMIC"],
            )
        )
        cold = DataSource(
            id="ds_cold",
            name="Cold start source",
            adapter_type="ARXIV",
            endpoint_or_query='all:"cold"',
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="WORKFLOW",
            auto_managed=True,
            validation_status="VALID",
        )
        proven = DataSource(
            id="ds_proven",
            name="Briefing hit source",
            adapter_type="ARXIV",
            endpoint_or_query='all:"proven"',
            adapter_config_json="{}",
            status="ACTIVE",
            created_by="WORKFLOW",
            auto_managed=True,
            validation_status="VALID",
        )
        session.add_all([cold, proven])
        session.add_all(
            [
                DomainSource(
                    domain_id="dom_protected",
                    data_source_id=cold.id,
                    bound_by="WORKFLOW",
                    auto_managed=True,
                    created_at=utcnow(),
                ),
                DomainSource(
                    domain_id="dom_protected",
                    data_source_id=proven.id,
                    bound_by="WORKFLOW",
                    auto_managed=True,
                    created_at=utcnow() - timedelta(days=60),
                    briefing_hit_count=1,
                ),
            ]
        )
        await session.flush()
        for source, prefix in ((cold, "cold"), (proven, "proven")):
            for index in range(20):
                evidence = Source(
                    id=f"src_{prefix}_{index}",
                    channel_id=source.id,
                    source_kind="ARXIV",
                    external_id=f"{prefix}-{index}",
                    title=f"Unrelated {prefix} {index}",
                    raw_content_hash=f"{prefix}-hash-{index}",
                    raw_excerpt="unrelated",
                    fetched_at=utcnow(),
                )
                session.add(evidence)
                await session.flush()
                session.add(
                    SourceDomainProcessing(
                        evidence_source_id=evidence.id,
                        domain_id="dom_protected",
                        status="SKIPPED",
                        updated_at=utcnow() + timedelta(seconds=index),
                    )
                )
        await session.commit()

    response = await client.post(
        "/api/v1/domains/dom_protected/source-review"
    )
    payload = response.json()["data"]
    assert await service.run_job(payload["job_id"]) == "COMPLETED"

    async with app.state.session_factory() as session:
        assert (
            await session.get(
                DomainSource, ("dom_protected", "ds_cold")
            )
            is not None
        )
        proven_binding = await session.get(
            DomainSource, ("dom_protected", "ds_proven")
        )
        assert proven_binding is not None
        assert proven_binding.briefing_hit_count == 1
        assert proven_binding.coverage_status == "GOOD"


async def test_audit_scheduler_prioritizes_failing_domain(
    client, app
):
    service = app.state.source_management_service
    async with app.state.session_factory() as session:
        for suffix, failures in (("old", 0), ("new", 3)):
            domain_id = f"dom_priority_{suffix}"
            source_id = f"ds_priority_{suffix}"
            session.add(
                SeedDomain(
                    id=domain_id,
                    name=f"Priority {suffix}",
                    normalized_name=f"priority{suffix}",
                    keywords_json="[]",
                    core_questions_json="[]",
                    aliases_json="[]",
                    scope_includes_json="[]",
                    scope_excludes_json="[]",
                    onboarding_status="READY",
                    is_active=True,
                    created_at=(
                        utcnow() - timedelta(days=30)
                        if suffix == "old"
                        else utcnow()
                    ),
                )
            )
            session.add(
                DataSource(
                    id=source_id,
                    name=f"Priority source {suffix}",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query=(
                        f"https://example.com/priority-{suffix}.xml"
                    ),
                    adapter_config_json="{}",
                    status="ACTIVE",
                    created_by="USER",
                    auto_managed=False,
                    consecutive_failures=failures,
                )
            )
            await session.flush()
            session.add(
                DomainSource(
                    domain_id=domain_id,
                    data_source_id=source_id,
                    bound_by="USER",
                    auto_managed=False,
                    coverage_status="GOOD",
                )
            )
        await session.commit()

    app.state.settings.source_management_domains_per_tick = 1
    collected: list[str] = []

    async def fake_enqueue(
        domain_id: str, *, trigger_source: str = "SCHEDULER"
    ):
        collected.append(domain_id)
        return {"job_id": "job_fake"}

    service.enqueue_domain_audit = fake_enqueue
    assert await service._scan_domain_audits() == 1
    assert collected == ["dom_priority_new"]


async def test_candidate_required_categories_patch_persists(
    client, app
):
    async with app.state.session_factory() as session:
        session.add(_candidate())
        await session.commit()

    response = await client.patch(
        "/api/v1/evolution/candidates/cand_source",
        json={"required_categories": ["OFFICIAL", "COMMUNITY"]},
    )
    assert response.status_code == 200, response.text
    candidate = response.json()["data"]
    assert candidate["source_need"]["required_categories"] == [
        "OFFICIAL",
        "COMMUNITY",
    ]
