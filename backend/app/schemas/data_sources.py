from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.source_categories import AuthorityTier, SourceCategory

AdapterType = Literal[
    "ARXIV",
    "SEMANTIC_SCHOLAR",
    "RSS_ATOM",
    "GITHUB_TOPIC",
    "WEB_MONITOR",
]
DataSourceStatus = Literal["ACTIVE", "PAUSED"]
ScheduleReason = Literal[
    "SCHEDULED", "NO_ACTIVE_DOMAIN", "PAUSED", "POOL_ONLY"
]
TriggerSource = Literal["SCHEDULER", "MANUAL"]
JobStatus = Literal[
    "PENDING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED"
]


class DataSourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    adapter_type: AdapterType
    endpoint_or_query: str = Field(..., min_length=1, max_length=2048)
    adapter_config: dict[str, Any] = Field(default_factory=dict)
    source_category: SourceCategory | None = None
    authority_tier: AuthorityTier | None = None
    topics: list[str] | None = Field(None, max_length=20)
    fetch_interval_sec: int = Field(21600, ge=60)
    status: DataSourceStatus = "ACTIVE"

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("信源名称不能为空。")
        return stripped

    @field_validator("endpoint_or_query")
    @classmethod
    def _strip_endpoint(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("端点或查询不能为空。")
        return stripped


class DataSourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=200)
    endpoint_or_query: str | None = Field(
        None, min_length=1, max_length=2048
    )
    adapter_config: dict[str, Any] | None = None
    source_category: SourceCategory | None = None
    authority_tier: AuthorityTier | None = None
    topics: list[str] | None = Field(None, max_length=20)
    fetch_interval_sec: int | None = Field(None, ge=60)
    status: DataSourceStatus | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("信源名称不能为空。")
        return stripped

    @field_validator("endpoint_or_query")
    @classmethod
    def _strip_endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("端点或查询不能为空。")
        return stripped


class BoundDomainOut(BaseModel):
    id: str
    name: str
    is_active: bool
    bound_by: str = "USER"
    auto_managed: bool = False
    coverage_status: str = "PENDING"
    last_relevant_at: str | None = None
    relevant_item_count: int = 0
    zero_relevance_streak: int = 0
    briefing_hit_count: int = 0
    last_briefing_hit_at: str | None = None


class ActiveJobOut(BaseModel):
    job_id: str
    trigger_source: TriggerSource
    status: Literal["PENDING", "RUNNING"]
    started_at: str | None = None


class DataSourceOut(BaseModel):
    id: str
    name: str
    adapter_type: AdapterType
    endpoint_or_query: str
    adapter_config: dict[str, Any]
    source_category: SourceCategory = "MEDIA"
    authority_tier: AuthorityTier = "NORMAL"
    topics: list[str] = Field(default_factory=list)
    fetch_interval_sec: int
    status: DataSourceStatus
    created_by: str = "USER"
    auto_managed: bool = False
    validation_status: str = "UNVERIFIED"
    quality_score: float | None = None
    last_validated_at: str | None = None
    retired_at: str | None = None
    retire_reason: str | None = None
    last_attempt_at: str | None = None
    last_fetched_at: str | None = None
    last_error: str | None = None
    consecutive_failures: int
    consecutive_empty_fetches: int = 0
    scheduled: bool
    schedule_reason: ScheduleReason
    bound_domains: list[BoundDomainOut] = Field(default_factory=list)
    bound_domain_count: int = 0
    active_bound_domain_count: int = 0
    briefing_hit_count: int = 0
    active_job: ActiveJobOut | None = None


class DataSourceListOut(BaseModel):
    items: list[DataSourceOut] = Field(default_factory=list)


class IngestionJobOut(BaseModel):
    job_id: str
    data_source_id: str
    refresh_domain_id: str | None = None
    trigger_source: TriggerSource
    status: JobStatus
    raw_item_count: int
    new_source_count: int
    dispatched_count: int
    error_message: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class DeleteSourceResultOut(BaseModel):
    deleted_subscription_count: int


class SourceBindingEventOut(BaseModel):
    id: str
    domain_id: str | None = None
    candidate_id: str | None = None
    data_source_id: str | None = None
    source_name: str | None = None
    action: str
    actor: str
    reason: str | None = None
    created_at: str | None = None


class SourceBindingEventListOut(BaseModel):
    items: list[SourceBindingEventOut] = Field(default_factory=list)


class SourceReviewOut(BaseModel):
    job_id: str
    status: str
    job_type: str
    candidate_id: str | None = None
    domain_id: str | None = None
