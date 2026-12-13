from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ModelSelection(BaseModel):
    provider_id: str
    model_id: str


class AtlasChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(..., min_length=1, max_length=20000)
    domain_id: str | None = None
    model_override: ModelSelection | None = None


class ActionExecuteRequest(BaseModel):
    decision: Literal[
        "CONFIRM_INGEST",
        "CONFIRM_CORRECTED",
        "FORCED_INGEST",
        "SKIP",
        "CONFIRM",
        "CANCEL",
    ]
    corrected_text: str | None = None
    active_domain_ids: list[str] | None = None


class AtlasActionOut(BaseModel):
    action_id: str
    action_type: str
    status: str
    options: list[str] = Field(default_factory=list)
    input: dict = Field(default_factory=dict)
    result: dict = Field(default_factory=dict)
    fact_check_record_id: str | None = None
    job_id: str | None = None
    job_status: str | None = None
    progress: dict | None = None
    error_message: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class AtlasMessageOut(BaseModel):
    message_id: int
    role: str
    content: str
    kind: str
    provider_id: str | None = None
    model_id: str | None = None
    model_display_name: str | None = None
    created_at: str | None = None
    metadata: dict = Field(default_factory=dict)
    action: AtlasActionOut | None = None


class AtlasSessionOut(BaseModel):
    session_id: str
    title: str
    created_at: str | None = None
    updated_at: str | None = None


class AtlasSessionsResponse(BaseModel):
    sessions: list[AtlasSessionOut]


class AtlasPendingActionOut(BaseModel):
    action_id: str
    action_type: str
    status: str
    summary: str = ""
    session_id: str
    session_title: str = ""
    created_at: str | None = None
    updated_at: str | None = None


class AtlasPendingActionsResponse(BaseModel):
    items: list[AtlasPendingActionOut]
    total: int


class AtlasSessionDetailResponse(BaseModel):
    session: AtlasSessionOut
    messages: list[AtlasMessageOut]
