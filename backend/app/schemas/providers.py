from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ProviderStatus = Literal[
    "CONNECTED",
    "NEEDS_RETEST",
    "TEST_FAILED",
    "NOT_CONFIGURED",
    "NO_KEY_REQUIRED",
]

ModelKind = Literal["CHAT", "EMBEDDING"]


class ModelOut(BaseModel):
    model_id: str
    display_name: str
    is_custom: bool
    model_kind: ModelKind
    enabled: bool
    is_selected: bool
    sort_order: int


class ProviderOut(BaseModel):
    provider_id: str
    name: str
    provider_type: str
    requires_key: bool
    apply_url: str
    apply_text: str
    endpoint: str
    has_key: bool
    api_key_hint: str | None = None
    connected: bool
    needs_retest: bool
    last_test_ok: bool | None = None
    last_test_latency_ms: int | None = None
    last_test_message: str | None = None
    last_test_at: datetime | None = None
    status: ProviderStatus
    models: list[ModelOut]


class StartupDefaultOut(BaseModel):
    provider_id: str
    model_id: str


class AvailableModelOut(BaseModel):
    provider_id: str
    provider_name: str
    model_id: str
    display_name: str
    is_startup_default: bool


class ProvidersResponse(BaseModel):
    providers: list[ProviderOut]
    startup_default: StartupDefaultOut | None = None
    available_models: list[AvailableModelOut]


class ModelDelta(BaseModel):
    model_id: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    model_kind: ModelKind | None = None
    enabled: bool | None = None
    is_selected: bool | None = None
    deleted: bool | None = None


class ProviderPatch(BaseModel):
    endpoint: str | None = Field(default=None, max_length=500)
    models: list[ModelDelta] | None = Field(default=None, max_length=200)


class KeySaveRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=1024)


class ProviderTestRequest(BaseModel):
    api_key: str | None = Field(default=None, max_length=1024)
    endpoint: str | None = Field(default=None, max_length=500)


class StartupDefaultRequest(BaseModel):
    provider_id: str = Field(min_length=1, max_length=100)
    model_id: str = Field(min_length=1, max_length=200)


class ModelIssueOut(BaseModel):
    model_id: str
    suggestion: str | None = None


class ModelAuditOut(BaseModel):
    """Result of matching local model ids against the provider catalog.

    ``performed`` is false when the provider exposes no model list, so names
    could not be validated without a billable inference request.
    """

    performed: bool
    remote_models: list[str] = Field(default_factory=list)
    model_kinds: dict[str, ModelKind] = Field(default_factory=dict)
    issues: list[ModelIssueOut] = Field(default_factory=list)


class TestResultOut(BaseModel):
    ok: bool
    latency_ms: int
    message: str
    model_audit: ModelAuditOut | None = None


class TestProviderResponse(BaseModel):
    result: TestResultOut
    snapshot: ProvidersResponse


class RemoteModelsResponse(BaseModel):
    provider_id: str
    models: list[str]
    model_kinds: dict[str, ModelKind] = Field(default_factory=dict)
