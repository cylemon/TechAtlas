from __future__ import annotations

from app.capabilities.base import CapabilityContext
from app.db.models import DataSource, DomainSource, SeedDomain


async def test_tool_usage_includes_zero_use_tools_and_recorded_calls(
    client, app
) -> None:
    await app.state.tool_usage_service.record(
        tool_name="search_graph",
        ok=True,
        degraded=False,
        duration_ms=42,
        session_id="sess_ops",
    )
    await app.state.tool_usage_service.record(
        tool_name="search_graph",
        ok=False,
        degraded=True,
        duration_ms=80,
        error_message="参数校验失败。",
        session_id="sess_ops",
    )

    response = await client.get(
        "/api/v1/ops/tool-usage", params={"days": 30}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total_calls"] == 2
    items = {item["tool_name"]: item for item in data["items"]}
    assert items["search_graph"]["calls"] == 2
    assert items["search_graph"]["failures"] == 1
    assert items["search_graph"]["degraded_count"] == 1
    assert items["search_graph"]["success_rate"] == 0.5
    assert items["search_graph"]["avg_duration_ms"] == 61.0
    assert "ingestion_status" not in items
    assert "list_domains" not in items
    assert "propose_knowledge" in items
    assert items["propose_knowledge"]["calls"] == 0
    assert items["propose_knowledge"]["success_rate"] is None
    assert "propose_graph_create" not in items
    assert "propose_intel_submission" not in items


async def test_tool_registry_records_success_and_failure(
    client, app
) -> None:
    ctx = CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=app.state.provider_router,
        settings=app.state.settings,
        session_id="sess_registry_usage",
    )
    result = await app.state.tool_registry.execute(
        "missing_tool", {}, ctx
    )
    assert result.ok is False
    assert result.degraded is True

    response = await client.get(
        "/api/v1/ops/tool-usage", params={"days": 30}
    )
    items = {
        item["tool_name"]: item
        for item in response.json()["data"]["items"]
    }
    assert items["missing_tool"]["calls"] == 1
    assert items["missing_tool"]["failures"] == 1


async def test_ingestion_status_ops_endpoint(client, app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_ops",
                name="Ops Domain",
                is_active=True,
            )
        )
        await session.flush()
        session.add(
            DataSource(
                id="ds_ops",
                name="Ops Feed",
                adapter_type="RSS_ATOM",
                endpoint_or_query="https://example.com/ops.xml",
                status="PAUSED",
            )
        )
        await session.flush()
        session.add(
            DomainSource(
                domain_id="dom_ops",
                data_source_id="ds_ops",
            )
        )
        await session.commit()

    response = await client.get(
        "/api/v1/ops/ingestion-status",
        params={"domain_id": "dom_ops", "limit": 5},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["found"] is True
    assert data["scope"]["domain_id"] == "dom_ops"
    assert data["summary"]["paused_source_count"] == 1
    assert data["sources"][0]["source_id"] == "ds_ops"

    issue_response = await client.get(
        "/api/v1/ops/ingestion-status",
        params={
            "domain_id": "dom_ops",
            "limit": 20,
            "problems_only": "true",
        },
    )
    assert issue_response.status_code == 200
    issues = issue_response.json()["data"]
    assert issues["problems_only"] is True
    assert issues["sources"] == []
    assert issues["summary"]["problem_source_count"] == 0
    assert issues["summary"]["healthy_source_count"] == 1
    assert issues["issues_truncated"] is False
