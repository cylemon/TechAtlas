from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.data_sources import AdapterType, DataSourceStatus
from app.source_categories import AuthorityTier, SourceCategory


class DomainUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Deterministic charter edits are available directly in the domain UI.
    # Atlas can still propose the same changes through DOMAIN_REVISION for an
    # AI review, but it is no longer the only path.
    is_active: bool | None = None
    name: str | None = Field(None, max_length=200)
    description: str | None = Field(None, max_length=4000)
    aliases: list[str] | None = None
    scope_includes: list[str] | None = None
    scope_excludes: list[str] | None = None
    keywords: list[str] | None = None
    core_questions: list[str] | None = None
    required_categories: list[SourceCategory] | None = None


class DomainChannelsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_ids: list[str]


class DomainChannelOut(BaseModel):
    id: str
    name: str
    adapter_type: AdapterType
    endpoint_or_query: str
    source_category: SourceCategory = "MEDIA"
    authority_tier: AuthorityTier = "NORMAL"
    fetch_interval_sec: int
    status: DataSourceStatus
    bound_by: str = "USER"
    auto_managed: bool = False
    coverage_status: str = "PENDING"
    last_relevant_at: str | None = None
    relevant_item_count: int = 0
    zero_relevance_streak: int = 0
    briefing_hit_count: int = 0
    last_briefing_hit_at: str | None = None


class DomainSourceCoverageOut(BaseModel):
    level: str = "NONE"
    active_source_count: int = 0
    pending_source_count: int = 0
    core_target: int = 15
    core_count: int = 0
    required_categories: list[SourceCategory] = Field(
        default_factory=list
    )
    categories: dict = Field(default_factory=dict)
    gaps: list[SourceCategory] = Field(default_factory=list)
    rejected_count: int = 0
    rejected_keys: list[str] = Field(default_factory=list)


class DomainProfileJobOut(BaseModel):
    job_id: str
    status: str
    progress: dict = Field(default_factory=dict)
    error_message: str | None = None
    created_at: str | None = None
    finished_at: str | None = None


class DomainRefreshJobOut(BaseModel):
    job_id: str
    status: str
    progress: dict = Field(default_factory=dict)
    result: dict | None = None
    error_message: str | None = None
    created_at: str | None = None
    finished_at: str | None = None


class DomainSourceJobOut(BaseModel):
    job_id: str
    job_type: str
    status: str
    progress: dict = Field(default_factory=dict)
    result: dict | None = None
    error_message: str | None = None
    created_at: str | None = None
    finished_at: str | None = None


class DomainOut(BaseModel):
    id: str
    name: str
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    scope_includes: list[str] = Field(default_factory=list)
    scope_excludes: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    core_questions: list[str] = Field(default_factory=list)
    required_categories: list[SourceCategory] = Field(
        default_factory=list
    )
    name_basis: str | None = None
    creation_source: str = "MIGRATION"
    charter_version: int = 1
    onboarding_status: str = "READY"
    source_coverage: dict = Field(default_factory=dict)
    is_active: bool
    accent_color: str | None = None
    channels: list[DomainChannelOut] = Field(default_factory=list)
    channel_count: int = 0
    entity_count: int = 0
    non_root_entity_count: int = 0
    relation_count: int = 0
    briefing_count: int = 0
    profile_job: DomainProfileJobOut | None = None
    refresh_job: DomainRefreshJobOut | None = None
    source_job: DomainSourceJobOut | None = None
    pending_admission_entity_count: int = 0
    pending_admission_relation_count: int = 0
    pending_processing_count: int = 0
    failed_processing_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class DomainListOut(BaseModel):
    items: list[DomainOut] = Field(default_factory=list)


class SourceEventUndoOut(BaseModel):
    event_id: str
    undone: bool = True
    action: str
    data_source_id: str
    source_name: str | None = None
    source_status: str
    onboarding_status: str


class DeleteDomainResultOut(BaseModel):
    deleted: bool = True
    deleted_entity_count: int = 0
    deleted_relation_count: int = 0
    deleted_evidence_link_count: int = 0
    deleted_briefing_count: int = 0
    deleted_candidate_count: int = 0
    deleted_subscription_count: int = 0
    deleted_processing_count: int = 0
    cancelled_job_count: int = 0
    cancelled_action_count: int = 0


class DomainNameReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)


class DomainNameConflictOut(BaseModel):
    domain_id: str
    domain_name: str
    match_type: str = "NAME"


class DomainNameDeterministicOut(BaseModel):
    valid: bool
    unique: bool
    errors: list[str] = Field(default_factory=list)
    conflicts: list[DomainNameConflictOut] = Field(
        default_factory=list
    )


class DomainNameAssessmentOut(BaseModel):
    verdict: Literal[
        "SUITABLE", "NEEDS_ADJUSTMENT", "UNSUITABLE"
    ]
    fit: Literal[
        "GOOD", "TOO_BROAD", "TOO_NARROW", "OFF_SCOPE", "UNCLEAR"
    ]
    overlap_notes: str = ""
    marketing_risk: str = ""
    suggestions: list[str] = Field(default_factory=list)
    summary: str = ""


class DomainNameReviewOut(BaseModel):
    verdict: Literal[
        "SUITABLE", "NEEDS_ADJUSTMENT", "UNSUITABLE"
    ]
    changed: bool = True
    deterministic: DomainNameDeterministicOut
    assessment: DomainNameAssessmentOut | None = None
    summary: str = ""
    degraded: bool = False
