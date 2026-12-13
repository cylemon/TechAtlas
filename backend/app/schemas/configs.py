from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScoutConfigOut(BaseModel):
    max_candidates_per_item: int


class SourceConfigOut(BaseModel):
    zero_relevance_unbind_threshold: int
    no_relevant_days: int
    max_sources_per_domain: int
    max_sources_per_category: int
    cold_start_days: int
    news_scan_include_patch: bool
    max_new_sources_per_day: int
    max_audits_per_day: int
    audit_interval_hours: int
    discovery_search_api_enabled: bool


class GovernanceConfigOut(BaseModel):
    scout: ScoutConfigOut
    source: SourceConfigOut


class ScoutConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_candidates_per_item: int = Field(..., ge=1, le=10)


class SourceConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zero_relevance_unbind_threshold: int = Field(
        ..., ge=1, le=200
    )
    no_relevant_days: int = Field(..., ge=1, le=730)
    max_sources_per_domain: int = Field(..., ge=1, le=30)
    max_sources_per_category: int | None = Field(
        None, ge=1, le=10
    )
    cold_start_days: int | None = Field(None, ge=0, le=365)
    news_scan_include_patch: bool | None = None
    max_new_sources_per_day: int = Field(..., ge=0, le=100)
    max_audits_per_day: int = Field(..., ge=0, le=200)
    audit_interval_hours: int = Field(..., ge=1, le=168)
    discovery_search_api_enabled: bool


class GovernanceConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scout: ScoutConfigUpdate | None = None
    source: SourceConfigUpdate | None = None

    @model_validator(mode="after")
    def _require_section(self):
        if self.scout is None and self.source is None:
            raise ValueError("至少提交一个治理参数分组。")
        return self
