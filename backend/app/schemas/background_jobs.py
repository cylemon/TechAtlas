from __future__ import annotations

from pydantic import BaseModel, Field


class BackgroundJobOut(BaseModel):
    job_id: str
    job_type: str
    status: str
    trigger_source: str
    action_id: str | None = None
    domain_id: str | None = None
    candidate_id: str | None = None
    input: dict = Field(default_factory=dict)
    progress: dict = Field(default_factory=dict)
    result: dict | None = None
    error_message: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
