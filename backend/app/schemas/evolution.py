from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.source_categories import SourceCategory

AdapterType = Literal[
    "ARXIV",
    "SEMANTIC_SCHOLAR",
    "RSS_ATOM",
    "GITHUB_TOPIC",
    "WEB_MONITOR",
]
SourcePlanMode = Literal["EXISTING", "NEW"]
SourcePlanOrigin = Literal["USER", "WORKFLOW"]
SourceValidationStatus = Literal[
    "VALID", "UNVERIFIED", "FAILED", "PENDING"
]


class CandidateOriginDomainOut(BaseModel):
    domain_id: str
    domain_name: str
    scenario: str | None = None
    first_seen_at: str | None = None
    last_seen_at: str | None = None
    is_deleted: bool = False


class CandidateScoutEvidenceOut(BaseModel):
    source_id: str
    quote: str


class CandidateSupportingSourceOut(BaseModel):
    evidence_source_id: str
    title: str | None = None
    url: str | None = None
    channel_id: str
    channel_name: str | None = None
    published_at: str | None = None
    fetched_at: str | None = None


class CandidateOut(BaseModel):
    id: str
    candidate_name: str
    normalized_key: str
    accent_color: str | None = None
    origins: list[str] = Field(default_factory=list)
    origin_session_id: str | None = None
    origin_context: dict = Field(default_factory=dict)
    duplicate_hints: list[dict] = Field(default_factory=list)
    status: str = "PENDING_CONFIRMATION"
    judgment_id: str | None = None
    judgment_status: str | None = None
    rejudging: bool = False
    judgment: dict | None = None
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    scope_includes: list[str] = Field(default_factory=list)
    scope_excludes: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    core_questions: list[str] = Field(default_factory=list)
    name_basis: str | None = None
    curator_rationale: str | None = None
    admission: dict = Field(default_factory=dict)
    validation: dict = Field(default_factory=dict)
    source_need: dict = Field(default_factory=dict)
    source_plan: dict = Field(default_factory=dict)
    source_plan_status: str = "NOT_REQUESTED"
    user_rejected_source_ids: list[str] = Field(default_factory=list)
    duplicate_domain_id: str | None = None
    duplicate_candidate_id: str | None = None
    charter_version: int = 1
    curated_at: str | None = None
    cross_domain_scenario: str | None = None
    recommendation_level: str = "EXPLORATORY"
    scout_confidence: float | None = None
    scout_rationale: str | None = None
    scout_evidence_quotes: list[CandidateScoutEvidenceOut] = Field(
        default_factory=list
    )
    supporting_source_count: int = 0
    supporting_sources: list[CandidateSupportingSourceOut] = Field(
        default_factory=list
    )
    origin_domains: list[CandidateOriginDomainOut] = Field(
        default_factory=list
    )
    promoted_domain_id: str | None = None
    first_seen_at: str | None = None
    last_seen_at: str | None = None
    last_scouted_at: str | None = None


class EvolutionOverviewOut(BaseModel):
    items: list[CandidateOut] = Field(default_factory=list)
    # Lifecycle counts plus the conversation/scout origin split.
    counts: dict[str, int] = Field(default_factory=dict)
    origin_counts: dict[str, int] = Field(default_factory=dict)


class DomainSourcePlanItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: SourcePlanMode
    existing_source_id: str | None = None
    suggestion_id: str | None = Field(None, max_length=64)
    origin: SourcePlanOrigin | None = None
    name: str = Field(..., min_length=1, max_length=200)
    adapter_type: AdapterType
    endpoint_or_query: str = Field(..., min_length=1, max_length=2048)
    source_category: SourceCategory | None = None
    adapter_config: dict = Field(default_factory=dict)
    fetch_interval_sec: int = Field(21600, ge=60)
    rationale: str = ""
    validation_status: SourceValidationStatus = "PENDING"
    quality_score: float | None = Field(None, ge=0.0, le=1.0)
    probe_summary: str = ""
    probed_at: str | None = None

    @field_validator("name", "endpoint_or_query")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("信源名称与端点不能为空。")
        return cleaned


class DomainSourcePlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DomainSourcePlanItemInput] = Field(default_factory=list)
    status: str | None = None
    rationale: str = ""
    checked_at: str | None = None
    error: str | None = None


class CandidatePatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_name: str | None = Field(None, min_length=1, max_length=200)
    aliases: list[str] | None = None
    description: str | None = Field(None, max_length=4000)
    scope_includes: list[str] | None = None
    scope_excludes: list[str] | None = None
    keywords: list[str] | None = None
    core_questions: list[str] | None = None
    required_categories: list[SourceCategory] | None = None
    source_plan: DomainSourcePlanInput | None = None
    user_rejected_source_ids: list[str] | None = None

    @field_validator("candidate_name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("候选名称不能为空。")
        return cleaned


class CandidateCardPromoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    create_active: bool = True
    allow_no_sources: bool = False


class CandidateCurateOut(BaseModel):
    candidate_id: str
    job_id: str
    status: str


class CandidateRejudgeOut(BaseModel):
    candidate_id: str
    job_id: str | None = None
    status: str = "JUDGING"


class CandidateDeleteOut(BaseModel):
    deleted: bool = True
    candidate_id: str
