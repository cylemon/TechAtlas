from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SourceRejectionOut(BaseModel):
    rejection_id: str
    domain_id: str | None = None
    candidate_id: str | None = None
    source_key: str
    data_source_id: str | None = None
    source_name: str | None = None
    adapter_type: str | None = None
    endpoint_or_query: str | None = None
    origin: Literal["USER", "WORKFLOW"] = "USER"
    reason: str | None = None
    created_at: str | None = None
    expires_at: str | None = None


class SourceRejectionListOut(BaseModel):
    items: list[SourceRejectionOut] = Field(default_factory=list)


class SourceRejectionActionOut(BaseModel):
    rejection_id: str
    source_key: str
    data_source_id: str | None = None
    restored: bool = True
    re_evaluated: bool = False
    job_id: str | None = None
    job_status: str | None = None
