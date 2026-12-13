from __future__ import annotations

import json
from datetime import timedelta

import pytest
from asgi_lifespan import LifespanManager

from app.capabilities.base import CapabilityContext
from app.capabilities.overviews import (
    IngestionStatusCapability,
    IngestionStatusInput,
)
from app.db.base import utcnow
from app.db.models import (
    DataSource,
    DomainSource,
    IngestionJob,
    SeedDomain,
    Source,
    SourceDomainProcessing,
)

DOMAIN_ID = "dom_overview"
OTHER_DOMAIN_ID = "dom_other"
SECRET = "topsecret-token"


@pytest.fixture
async def live_app(app):
    async with LifespanManager(app):
        yield app


def _ctx(app) -> CapabilityContext:
    return CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=app.state.provider_router,
        settings=app.state.settings,
    )


async def _run(app, name: str, payload) -> dict:
    if name == "ingestion_status":
        assert isinstance(payload, IngestionStatusInput)
        return await IngestionStatusCapability().snapshot(
            app.state.session_factory,
            domain_id=payload.domain_id,
            limit=payload.limit,
            problems_only=payload.problems_only,
            extraction_row_timeout_sec=(
                app.state.settings.extraction_row_timeout_sec
            ),
        )
    return await app.state.tool_registry.run_capability(
        name, payload, _ctx(app)
    )


def _source_record(source_id: str, hash_suffix: str) -> Source:
    return Source(
        id=source_id,
        source_kind="RSS_ATOM",
        title=f"来源 {hash_suffix}",
        raw_excerpt="原文片段",
        raw_content_hash=f"hash-{hash_suffix}",
        fetched_at=utcnow(),
    )


async def test_ingestion_status_global_reports_failures_without_config(
    live_app,
) -> None:
    app = live_app
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add_all(
            [
                SeedDomain(
                    id=DOMAIN_ID,
                    name="Agent Systems",
                    is_active=True,
                ),
                SeedDomain(
                    id=OTHER_DOMAIN_ID,
                    name="Other Domain",
                    is_active=False,
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                DataSource(
                    id="ds_fail",
                    name="Failing Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query=(
                        f"https://user:{SECRET}@secret.example/feed"
                    ),
                    adapter_config_json=json.dumps(
                        {"Authorization": f"Bearer {SECRET}"}
                    ),
                    status="ACTIVE",
                    last_attempt_at=now - timedelta(minutes=30),
                    last_fetched_at=now - timedelta(days=1),
                    last_error="订阅源返回 HTTP 500。",
                    consecutive_failures=3,
                ),
                DataSource(
                    id="ds_ok",
                    name="Healthy arXiv",
                    adapter_type="ARXIV",
                    endpoint_or_query=(
                        f"https://secret.example/arxiv?q={SECRET}"
                    ),
                    status="ACTIVE",
                    last_attempt_at=now - timedelta(minutes=10),
                    last_fetched_at=now - timedelta(minutes=10),
                ),
                DataSource(
                    id="ds_paused",
                    name="Paused Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query=(
                        f"https://secret.example/paused?token={SECRET}"
                    ),
                    status="PAUSED",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_fail",
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_ok",
                ),
                DomainSource(
                    domain_id=OTHER_DOMAIN_ID,
                    data_source_id="ds_paused",
                ),
                _source_record("src_retry", "retry2"),
                _source_record("src_exhausted", "exhausted2"),
                _source_record("src_done", "done2"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                IngestionJob(
                    id="job_completed",
                    data_source_id="ds_fail",
                    trigger_source="SCHEDULER",
                    status="COMPLETED",
                    raw_item_count=10,
                    new_source_count=3,
                    dispatched_count=2,
                    created_at=now - timedelta(hours=2),
                    started_at=now - timedelta(hours=2),
                    finished_at=now - timedelta(hours=2)
                    + timedelta(minutes=1),
                ),
                IngestionJob(
                    id="job_failed",
                    data_source_id="ds_fail",
                    trigger_source="SCHEDULER",
                    status="FAILED",
                    error_message="订阅源返回 HTTP 500。",
                    created_at=now - timedelta(hours=1),
                    started_at=now - timedelta(hours=1),
                    finished_at=now - timedelta(hours=1)
                    + timedelta(minutes=1),
                ),
                IngestionJob(
                    id="job_pending",
                    data_source_id="ds_ok",
                    trigger_source="SCHEDULER",
                    status="PENDING",
                    created_at=now - timedelta(minutes=5),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_retry",
                    domain_id=DOMAIN_ID,
                    status="FAILED",
                    attempts=1,
                    last_error="模型返回非法 JSON。",
                    next_retry_at=now + timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=10),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_exhausted",
                    domain_id=OTHER_DOMAIN_ID,
                    status="FAILED",
                    attempts=3,
                    last_error="原文证据不足。",
                    updated_at=now - timedelta(minutes=20),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_done",
                    domain_id=DOMAIN_ID,
                    status="DONE",
                ),
            ]
        )
        await session.commit()

    result = await _run(
        app,
        "ingestion_status",
        IngestionStatusInput(),
    )

    assert result["found"] is True
    assert result["scope"] == {
        "domain_id": None,
        "domain_name": None,
    }
    summary = result["summary"]
    assert summary["data_source_count"] == 3
    assert summary["active_source_count"] == 2
    assert summary["paused_source_count"] == 1
    assert summary["failing_source_count"] == 1
    assert summary["problem_source_count"] == 1
    assert summary["healthy_source_count"] == 2
    assert summary["failed_source_count"] == 1
    assert summary["empty_fetch_source_count"] == 0
    assert summary["stalled_source_count"] == 0
    assert summary["retrying_source_count"] == 0
    assert summary["paused_with_error_count"] == 0
    assert summary["active_job_count"] == 1
    assert summary["processing_counts"] == {
        "PENDING": 0,
        "RUNNING": 0,
        "DONE": 1,
        "SKIPPED": 0,
        "FAILED": 2,
    }
    assert summary["stuck_processing_count"] == 0
    assert summary["retrying_processing_count"] == 1
    assert summary["exhausted_processing_count"] == 1
    assert result["problems_only"] is False
    assert result["issues_truncated"] is False
    assert result["failed_processing_truncated"] is False

    assert [item["source_id"] for item in result["sources"]] == [
        "ds_fail",
        "ds_ok",
        "ds_paused",
    ]
    assert result["sources"][0]["consecutive_failures"] == 3
    assert result["sources"][0]["last_error"] == "订阅源返回 HTTP 500。"
    assert result["sources"][0]["schedule_reason"] == "SCHEDULED"
    assert result["sources"][1]["active_job_status"] == "PENDING"
    assert result["sources"][2]["schedule_reason"] == "PAUSED"
    assert result["sources"][0]["issue_type"] == "FETCH_FAILED"
    assert result["sources"][0]["issue_severity"] == "danger"
    assert "连续失败 3 次" in result["sources"][0]["issue_message"]
    assert result["sources"][0]["last_failed_job_at"] is not None
    assert result["sources"][1]["issue_type"] is None
    assert result["sources"][1]["last_failed_job_at"] is None
    assert result["sources"][2]["issue_type"] is None
    for item in result["sources"]:
        assert set(item) == {
            "source_id",
            "name",
            "adapter_type",
            "status",
            "last_attempt_at",
            "last_fetched_at",
            "last_failed_job_at",
            "last_error",
            "consecutive_failures",
            "consecutive_empty_fetches",
            "schedule_reason",
            "active_job_status",
            "issue_type",
            "issue_severity",
            "issue_message",
        }

    assert [item["job_id"] for item in result["recent_jobs"]] == [
        "job_pending",
        "job_failed",
        "job_completed",
    ]
    assert result["recent_jobs"][1]["source_name"] == "Failing Feed"

    failed = result["failed_processing"]
    assert [item["source_id"] for item in failed] == [
        "src_retry",
        "src_exhausted",
    ]
    assert failed[0]["domain_name"] == "Agent Systems"
    assert failed[0]["last_error"] == "模型返回非法 JSON。"
    assert failed[0]["retryable"] is True
    assert failed[1]["attempts"] == 3
    assert failed[1]["retryable"] is False
    assert "截断摘要" in (result["note"] or "")

    serialized = json.dumps(result, ensure_ascii=False)
    assert SECRET not in serialized
    assert "secret.example" not in serialized
    assert "endpoint_or_query" not in serialized
    assert "adapter_config" not in serialized
    assert "Authorization" not in serialized
    assert len(serialized) < 4000


async def test_ingestion_status_problems_only_classifies_and_truncates(
    live_app,
) -> None:
    app = live_app
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Agent Systems",
                is_active=True,
            )
        )
        await session.flush()
        session.add_all(
            [
                DataSource(
                    id="ds_healthy",
                    name="Healthy Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://healthy.example/feed",
                    status="ACTIVE",
                    fetch_interval_sec=3600,
                    last_attempt_at=now - timedelta(minutes=10),
                ),
                DataSource(
                    id="ds_failed",
                    name="Failed Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://failed.example/feed",
                    status="ACTIVE",
                    fetch_interval_sec=3600,
                    last_attempt_at=now - timedelta(minutes=40),
                    last_error="HTTP 502。",
                    consecutive_failures=3,
                ),
                DataSource(
                    id="ds_stalled",
                    name="Stalled Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://stalled.example/feed",
                    status="ACTIVE",
                    fetch_interval_sec=3600,
                    last_attempt_at=now - timedelta(hours=5),
                ),
                DataSource(
                    id="ds_empty",
                    name="Empty Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://empty.example/feed",
                    status="ACTIVE",
                    fetch_interval_sec=3600,
                    last_attempt_at=now - timedelta(minutes=20),
                    last_fetched_at=now - timedelta(minutes=20),
                    consecutive_empty_fetches=3,
                ),
                DataSource(
                    id="ds_retrying",
                    name="Retrying Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://retrying.example/feed",
                    status="ACTIVE",
                    fetch_interval_sec=3600,
                    last_attempt_at=now - timedelta(minutes=5),
                    last_error="HTTP 503。",
                    consecutive_failures=2,
                ),
                DataSource(
                    id="ds_no_domain",
                    name="Unbound Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://unbound.example/feed",
                    status="ACTIVE",
                    fetch_interval_sec=3600,
                ),
                DataSource(
                    id="ds_paused_error",
                    name="Paused Error Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://paused.example/feed",
                    status="PAUSED",
                    last_error="解析失败。",
                ),
                DataSource(
                    id="ds_paused_ok",
                    name="Paused Clean Feed",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query="https://clean.example/feed",
                    status="PAUSED",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_healthy",
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_failed",
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_stalled",
                    created_at=now - timedelta(days=3),
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_empty",
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_retrying",
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_paused_error",
                ),
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_paused_ok",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                _source_record("src_stuck_pending", "stuck-pending"),
                _source_record("src_stuck_running", "stuck-running"),
                _source_record("src_pending_fresh", "pending-fresh"),
                _source_record("src_retry", "problems-retry"),
                _source_record("src_exhausted", "problems-exhausted"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                SourceDomainProcessing(
                    evidence_source_id="src_stuck_pending",
                    domain_id=DOMAIN_ID,
                    status="PENDING",
                    updated_at=now - timedelta(minutes=45),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_stuck_running",
                    domain_id=DOMAIN_ID,
                    status="RUNNING",
                    updated_at=now - timedelta(minutes=20),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_pending_fresh",
                    domain_id=DOMAIN_ID,
                    status="PENDING",
                    updated_at=now - timedelta(minutes=2),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_retry",
                    domain_id=DOMAIN_ID,
                    status="FAILED",
                    attempts=1,
                    last_error="模型超时。",
                    next_retry_at=now + timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=5),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_exhausted",
                    domain_id=DOMAIN_ID,
                    status="FAILED",
                    attempts=3,
                    last_error="重试耗尽。",
                    updated_at=now - timedelta(minutes=6),
                ),
            ]
        )
        await session.commit()

    result = await _run(
        app,
        "ingestion_status",
        IngestionStatusInput(
            limit=10,
            problems_only=True,
        ),
    )

    assert result["problems_only"] is True
    assert [item["source_id"] for item in result["sources"]] == [
        "ds_failed",
        "ds_empty",
        "ds_stalled",
        "ds_paused_error",
    ]
    assert [
        item["issue_type"] for item in result["sources"]
    ] == [
        "FETCH_FAILED",
        "EMPTY_FETCH",
        "STALLED",
        "PAUSED_WITH_ERROR",
    ]
    assert all(
        item["issue_severity"] in {"danger", "warning"}
        for item in result["sources"]
    )
    assert result["sources"][1]["consecutive_empty_fetches"] == 3
    summary = result["summary"]
    assert summary["data_source_count"] == 8
    assert summary["problem_source_count"] == 4
    assert summary["healthy_source_count"] == 4
    assert summary["failed_source_count"] == 1
    assert summary["empty_fetch_source_count"] == 1
    assert summary["stalled_source_count"] == 1
    assert summary["retrying_source_count"] == 1
    assert summary["paused_with_error_count"] == 1
    assert summary["stuck_processing_count"] == 2
    assert summary["retrying_processing_count"] == 1
    assert summary["exhausted_processing_count"] == 1
    assert result["issues_truncated"] is False
    assert [
        item["source_id"] for item in result["failed_processing"]
    ] == ["src_exhausted"]
    assert result["failed_processing"][0]["retryable"] is False

    limited = await _run(
        app,
        "ingestion_status",
        IngestionStatusInput(
            limit=1,
            problems_only=True,
        ),
    )
    assert [item["source_id"] for item in limited["sources"]] == [
        "ds_failed"
    ]
    assert limited["issues_truncated"] is True
    assert limited["sources_truncated"] is True
    assert limited["summary"]["healthy_source_count"] == 4


async def test_ingestion_status_domain_scope_filters_accounting(
    live_app,
) -> None:
    app = live_app
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add_all(
            [
                SeedDomain(
                    id=DOMAIN_ID,
                    name="Agent Systems",
                    is_active=True,
                ),
                SeedDomain(
                    id=OTHER_DOMAIN_ID,
                    name="Other Domain",
                    is_active=True,
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                DataSource(
                    id="ds_a",
                    name="Feed A",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query=f"https://a.example/{SECRET}",
                    status="ACTIVE",
                ),
                DataSource(
                    id="ds_b",
                    name="Feed B",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query=f"https://b.example/{SECRET}",
                    status="ACTIVE",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id="ds_a",
                ),
                DomainSource(
                    domain_id=OTHER_DOMAIN_ID,
                    data_source_id="ds_b",
                ),
                _source_record("src_a", "scope-a"),
                _source_record("src_b", "scope-b"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                IngestionJob(
                    id="job_a",
                    data_source_id="ds_a",
                    trigger_source="SCHEDULER",
                    status="COMPLETED",
                    created_at=now - timedelta(minutes=5),
                ),
                IngestionJob(
                    id="job_b",
                    data_source_id="ds_b",
                    trigger_source="SCHEDULER",
                    status="COMPLETED",
                    created_at=now - timedelta(minutes=1),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_a",
                    domain_id=DOMAIN_ID,
                    status="FAILED",
                    attempts=1,
                    last_error="领域 A 失败。",
                    next_retry_at=now + timedelta(minutes=5),
                ),
                SourceDomainProcessing(
                    evidence_source_id="src_b",
                    domain_id=OTHER_DOMAIN_ID,
                    status="PENDING",
                ),
            ]
        )
        await session.commit()

    result = await _run(
        app,
        "ingestion_status",
        IngestionStatusInput(domain_id=DOMAIN_ID),
    )

    assert result["found"] is True
    assert result["scope"] == {
        "domain_id": DOMAIN_ID,
        "domain_name": "Agent Systems",
    }
    assert result["summary"]["data_source_count"] == 1
    assert result["summary"]["active_source_count"] == 1
    assert result["summary"]["paused_source_count"] == 0
    assert result["summary"]["processing_counts"] == {
        "PENDING": 0,
        "RUNNING": 0,
        "DONE": 0,
        "SKIPPED": 0,
        "FAILED": 1,
    }
    assert [item["source_id"] for item in result["sources"]] == [
        "ds_a"
    ]
    assert [item["job_id"] for item in result["recent_jobs"]] == [
        "job_a"
    ]
    assert [
        item["source_id"] for item in result["failed_processing"]
    ] == ["src_a"]


async def test_ingestion_status_unknown_domain_returns_found_false(
    live_app,
) -> None:
    app = live_app
    result = await _run(
        app,
        "ingestion_status",
        IngestionStatusInput(domain_id="dom_missing"),
    )
    assert result["found"] is False
    assert result["scope"]["domain_id"] == "dom_missing"
    assert result["note"] == "领域不存在或已被删除。"


async def test_ingestion_status_trims_detail_to_budget(
    live_app,
) -> None:
    app = live_app
    now = utcnow()
    long_error = "错" * 120
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=DOMAIN_ID,
                name="Agent Systems",
                is_active=True,
            )
        )
        await session.flush()
        session.add_all(
            [
                DataSource(
                    id=f"ds_trim_{index}",
                    name=f"信源{index}",
                    adapter_type="RSS_ATOM",
                    endpoint_or_query=(
                        f"https://trim{index}.example/{SECRET}"
                    ),
                    status="ACTIVE",
                    consecutive_failures=3,
                    last_error=long_error,
                )
                for index in range(10)
            ]
        )
        await session.flush()
        session.add_all(
            [
                DomainSource(
                    domain_id=DOMAIN_ID,
                    data_source_id=f"ds_trim_{index}",
                )
                for index in range(10)
            ]
        )
        await session.flush()
        session.add_all(
            [
                _source_record(
                    f"src_trim_{index}", f"trim-{index}"
                )
                for index in range(6)
            ]
        )
        await session.flush()
        session.add_all(
            [
                IngestionJob(
                    id=f"job_trim_{index}",
                    data_source_id=f"ds_trim_{index}",
                    trigger_source="SCHEDULER",
                    status="FAILED",
                    error_message=long_error,
                    created_at=now - timedelta(minutes=index),
                )
                for index in range(6)
            ]
            + [
                SourceDomainProcessing(
                    evidence_source_id=f"src_trim_{index}",
                    domain_id=DOMAIN_ID,
                    status="FAILED",
                    attempts=1,
                    last_error=long_error,
                    next_retry_at=now + timedelta(minutes=5),
                    updated_at=now - timedelta(minutes=index),
                )
                for index in range(6)
            ]
        )
        await session.commit()

    result = await _run(
        app,
        "ingestion_status",
        IngestionStatusInput(
            domain_id=DOMAIN_ID, limit=10
        ),
    )

    serialized = json.dumps(result, ensure_ascii=False)
    assert len(serialized) < 4000
    assert result["summary"]["data_source_count"] == 10
    assert result["summary"]["failing_source_count"] == 10
    assert result["summary"]["processing_counts"]["FAILED"] == 6
    assert "truncated_sections" in result
    assert set(result["truncated_sections"]) <= {
        "recent_jobs",
        "failed_processing",
        "sources",
    }
    assert result["sources_truncated"] is True
    assert SECRET not in serialized
    assert "trim0.example" not in serialized


async def test_ingestion_status_is_not_exposed_as_agent_tool(
    live_app,
) -> None:
    app = live_app
    assert app.state.capability_registry.get("ingestion_status") is None

    schemas = {
        tool["function"]["name"]: tool["function"]
        for tool in app.state.tool_registry.tool_schemas()
    }
    assert "get_domain_overview" not in schemas
    assert "ingestion_status" not in schemas
    serialized = json.dumps(schemas, ensure_ascii=False)
    assert "endpoint_or_query" not in serialized
    assert "adapter_config" not in serialized
    assert "api_key" not in serialized
