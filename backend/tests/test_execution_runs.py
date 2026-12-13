from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.capabilities.base import CapabilityContext
from app.capabilities.registry import ToolExecutionResult
from app.db.base import utcnow
from app.db.models import ExecutionRun
from app.services.execution_runs import (
    record_model_usage,
    track_execution_unit,
)
from app.workflows.atlas_runner import AtlasRunner


async def test_execution_run_records_usage_and_nested_parent(
    client, app
) -> None:
    async with track_execution_unit(
        "atlas",
        trigger_source="AGENT",
        run_ref_type="SESSION",
        run_ref_id="sess_runs",
    ) as parent:
        record_model_usage(
            {
                "prompt_tokens": 10,
                "completion_tokens": 5,
            },
            provider_id="provider_a",
            model_id="model_a",
            duration_ms=100,
        )
        async with track_execution_unit(
            "source_management",
            trigger_source="AGENT",
            run_ref_type="CANDIDATE_SOURCE",
        ) as child:
            record_model_usage(
                {
                    "prompt_tokens": 20,
                    "completion_tokens": 10,
                    "total_tokens": 30,
                },
                provider_id="provider_a",
                model_id="model_a",
                duration_ms=50,
            )
        record_model_usage(
            None,
            provider_id="provider_a",
            model_id="model_a",
            duration_ms=25,
        )

    await app.state.execution_run_service.flush()
    async with app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(ExecutionRun).order_by(
                    ExecutionRun.started_at,
                    ExecutionRun.id,
                )
            )
        ).scalars().all()

    by_key = {row.unit_key: row for row in rows}
    atlas = by_key["atlas"]
    assert atlas.unit_type == "AGENT"
    assert atlas.status == "SUCCEEDED"
    assert atlas.llm_calls == 2
    assert atlas.prompt_tokens == 10
    assert atlas.completion_tokens == 5
    assert atlas.total_tokens == 15
    assert atlas.usage_missing is True
    assert atlas.provider_id == "provider_a"
    assert atlas.model_id == "model_a"
    assert atlas.parent_run_id is None

    source_management = by_key["source_management"]
    assert source_management.unit_type == "WORKFLOW"
    assert source_management.status == "SUCCEEDED"
    assert source_management.llm_calls == 1
    assert source_management.total_tokens == 30
    assert source_management.parent_run_id == parent.id
    assert child.parent_run_id == parent.id


async def test_execution_run_degrades_and_fails(client, app) -> None:
    async with track_execution_unit(
        "briefing", trigger_source="EVENT"
    ) as run:
        run.mark_degraded("使用模板回退。")

    with pytest.raises(RuntimeError):
        async with track_execution_unit(
            "domain_scout", trigger_source="EVENT"
        ):
            raise RuntimeError("模型调用失败")

    await app.state.execution_run_service.flush()
    async with app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(ExecutionRun).order_by(ExecutionRun.id)
            )
        ).scalars().all()

    by_key = {row.unit_key: row for row in rows}
    assert by_key["briefing"].status == "DEGRADED"
    assert by_key["briefing"].error_message == "使用模板回退。"
    assert by_key["domain_scout"].status == "FAILED"
    assert "模型调用失败" in (
        by_key["domain_scout"].error_message or ""
    )


async def test_execution_usage_api_reports_all_units(
    client, app
) -> None:
    async with track_execution_unit(
        "atlas",
        trigger_source="AGENT",
        run_ref_type="SESSION",
        run_ref_id="sess_usage_api",
    ):
        record_model_usage(
            {"prompt_tokens": 10, "completion_tokens": 5},
            provider_id="provider_a",
            model_id="model_a",
            duration_ms=100,
        )

    with pytest.raises(RuntimeError):
        async with track_execution_unit(
            "domain_scout", trigger_source="EVENT"
        ):
            raise RuntimeError("scout boom")

    await app.state.execution_run_service.flush()
    response = await client.get(
        "/api/v1/ops/execution-usage", params={"days": 30}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total_runs"] == 2
    assert data["total_tokens"] == 15

    items = {item["unit_key"]: item for item in data["items"]}
    assert len(items) == 9
    assert items["atlas"]["unit_type"] == "AGENT"
    assert items["atlas"]["metrics_available"] is True
    assert items["embedding"]["metrics_available"] is True
    assert items["embedding"]["runs"] == 0
    assert items["atlas"]["runs"] == 1
    assert items["atlas"]["success_rate"] == 1.0
    assert items["atlas"]["total_tokens"] == 15
    assert items["atlas"]["tokens_per_run"] == 15.0
    assert items["atlas"]["tokens_per_success"] == 15.0

    assert items["domain_scout"]["failed"] == 1
    assert items["domain_scout"]["success_rate"] == 0.0
    assert items["domain_scout"]["total_tokens"] is None
    assert items["domain_scout"]["failed_tokens"] is None

    assert items["domain_profile"]["runs"] == 0
    assert items["domain_profile"]["success_rate"] is None
    assert items["domain_profile"]["last_run_at"] is None

    assert data["recent_failures"][0]["unit_key"] == "domain_scout"
    assert "scout boom" in data["recent_failures"][0][
        "error_message"
    ]


async def test_execution_runs_api_filters_anomalies_and_truncates(
    client, app
) -> None:
    for index in range(2):
        with pytest.raises(RuntimeError):
            async with track_execution_unit(
                "atlas",
                trigger_source="AGENT",
                run_ref_type="SESSION",
                run_ref_id=f"sess_runs_api_{index}",
            ) as run:
                run.record_usage(
                    {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                    },
                    provider_id="provider_a",
                    model_id="model_a",
                    duration_ms=100,
                )
                raise RuntimeError(f"atlas boom {index}")

    async with track_execution_unit(
        "briefing", trigger_source="EVENT"
    ) as run:
        run.mark_degraded("使用模板回退。")

    async with track_execution_unit(
        "domain_scout", trigger_source="EVENT"
    ):
        pass

    await app.state.execution_run_service.flush()

    response = await client.get(
        "/api/v1/ops/execution-runs",
        params={"unit_key": "atlas", "limit": 1},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["days"] == 30
    assert data["truncated"] is True
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["unit_key"] == "atlas"
    assert item["unit_type"] == "AGENT"
    assert item["status"] == "FAILED"
    assert item["total_tokens"] == 15
    assert item["provider_id"] == "provider_a"
    assert item["model_id"] == "model_a"
    assert "atlas boom" in (item["error_message"] or "")
    assert item["run_ref_type"] == "SESSION"

    all_anomalies = await client.get(
        "/api/v1/ops/execution-runs", params={"days": 30}
    )
    anomalies = all_anomalies.json()["data"]["items"]
    assert {row["unit_key"] for row in anomalies} == {
        "atlas",
        "briefing",
    }
    assert all(
        row["status"] in {"FAILED", "DEGRADED"}
        for row in anomalies
    )

    failed_only = await client.get(
        "/api/v1/ops/execution-runs",
        params={"status": "FAILED", "days": 30},
    )
    rows = failed_only.json()["data"]["items"]
    assert rows
    assert {row["status"] for row in rows} == {"FAILED"}

    serialized = all_anomalies.text
    assert "messages" not in serialized
    assert "tool_calls" not in serialized
    assert "prompt_content" not in serialized


async def test_recover_interrupted_execution_runs(client, app) -> None:
    now = utcnow()
    async with app.state.session_factory() as session:
        session.add(
            ExecutionRun(
                id="run_interrupted",
                unit_key="atlas",
                unit_type="AGENT",
                display_name="Atlas",
                trigger_source="AGENT",
                status="RUNNING",
                started_at=now,
                created_at=now,
            )
        )
        await session.commit()

    recovered = await app.state.execution_run_service.recover_interrupted()
    assert recovered == 1

    async with app.state.session_factory() as session:
        row = await session.get(ExecutionRun, "run_interrupted")
    assert row is not None
    assert row.status == "FAILED"
    assert row.finished_at is not None
    assert row.error_message == "进程重启，运行中断。"


class _TwoStepRouter:
    def __init__(self) -> None:
        self.calls = 0

    async def resolve_runtime(self, selection):
        return SimpleNamespace(
            provider_id="fake",
            model_id="fake-model",
            model_display_name="Fake Model",
        )

    async def stream_chat_with_tools(
        self,
        *,
        messages,
        tools,
        temperature=0.2,
        selection=None,
        model=None,
    ):
        self.calls += 1
        if self.calls == 1:
            yield {
                "type": "done",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "name": "dummy",
                        "arguments": {},
                    }
                ],
                "finish_reason": "tool_calls",
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 2,
                    "total_tokens": 12,
                },
            }
            return
        yield {"type": "text_delta", "text": "完成"}
        yield {
            "type": "done",
            "content": "完成",
            "tool_calls": [],
            "finish_reason": "stop",
            "usage": {
                "prompt_tokens": 8,
                "completion_tokens": 3,
                "total_tokens": 11,
            },
        }


class _DummyTools:
    def tool_schemas(self):
        return []

    async def execute(self, name, arguments, ctx):
        return ToolExecutionResult(ok=True, data={"ok": True})


async def test_atlas_runner_accumulates_usage_across_steps() -> None:
    runner = AtlasRunner(_TwoStepRouter(), _DummyTools())
    ctx = CapabilityContext(
        session_factory=None,
        provider_router=None,
        settings=None,
    )
    events = [
        event
        async for event in runner.run(
            messages=[{"role": "user", "content": "hi"}],
            system_prompt="system",
            selection=None,
            ctx=ctx,
        )
    ]
    final = next(
        event for event in events if event["type"] == "final"
    )
    assert final["data"]["usage"] == {
        "prompt_tokens": 18,
        "completion_tokens": 5,
        "total_tokens": 23,
    }
