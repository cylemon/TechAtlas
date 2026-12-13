from __future__ import annotations

from pydantic import BaseModel, Field


class ToolUsageItemOut(BaseModel):
    tool_name: str
    calls: int
    successes: int
    failures: int
    degraded_count: int
    success_rate: float | None = None
    avg_duration_ms: float
    last_used_at: str | None = None


class ToolUsageOut(BaseModel):
    days: int
    since: str
    total_calls: int
    items: list[ToolUsageItemOut] = Field(default_factory=list)


class ExecutionUsageItemOut(BaseModel):
    unit_key: str
    display_name: str
    unit_type: str
    group_label: str
    work_unit: str
    role: str
    metrics_available: bool = True
    runs: int
    running: int
    succeeded: int
    degraded: int
    failed: int
    cancelled: int
    success_rate: float | None = None
    avg_duration_ms: float | None = None
    avg_model_duration_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    tokens_per_run: float | None = None
    tokens_per_success: float | None = None
    failed_tokens: int | None = None
    token_runs: int = 0
    usage_missing_runs: int = 0
    last_run_at: str | None = None


class RecentExecutionFailureOut(BaseModel):
    run_id: str
    unit_key: str
    display_name: str
    unit_type: str
    status: str
    started_at: str | None = None
    duration_ms: int | None = None
    error_message: str | None = None
    run_ref_type: str | None = None
    run_ref_id: str | None = None


class ExecutionUsageOut(BaseModel):
    days: int
    since: str
    total_runs: int
    total_tokens: int | None = None
    usage_missing_runs: int = 0
    items: list[ExecutionUsageItemOut] = Field(default_factory=list)
    recent_failures: list[RecentExecutionFailureOut] = Field(
        default_factory=list
    )


class ExecutionRunItemOut(BaseModel):
    run_id: str
    unit_key: str
    display_name: str
    unit_type: str
    status: str
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    model_duration_ms: int | None = None
    total_tokens: int | None = None
    provider_id: str | None = None
    model_id: str | None = None
    run_ref_type: str | None = None
    run_ref_id: str | None = None
    error_message: str | None = None


class ExecutionRunListOut(BaseModel):
    days: int
    since: str
    truncated: bool
    items: list[ExecutionRunItemOut] = Field(default_factory=list)


class ContentChangeCitationOut(BaseModel):
    label: str = ""
    kind: str = ""
    url: str | None = None
    secondary: str | None = None


class ContentChangeOut(BaseModel):
    change_id: str
    entry_id: str
    seq: int
    briefing_id: str
    briefing_date: str
    domain_id: str
    domain_name: str | None = None
    kind: str
    factuality: str
    title: str | None = None
    text: str
    citation: str | None = None
    citation_entry: ContentChangeCitationOut | None = None
    target_type: str | None = None
    target_id: str | None = None
    occurred_at: str | None = None
    created_at: str | None = None
    status: str = "ACTIVE"
    payload: dict = Field(default_factory=dict)


class ContentChangesOut(BaseModel):
    changes: list[ContentChangeOut] = Field(default_factory=list)
    total: int = 0
    has_more: bool = False
    next_offset: int | None = None
    days: int = 30
    kinds: list[str] = Field(default_factory=list)
