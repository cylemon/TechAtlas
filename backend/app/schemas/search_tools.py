from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SearchToolProviderType = Literal["TAVILY", "SEARXNG"]
SearchToolStatus = Literal[
    "CONNECTED", "UNTESTED", "ERROR", "DISABLED"
]


class SearchToolOut(BaseModel):
    id: str
    name: str
    provider_type: str
    provider_name: str
    endpoint: str
    requires_key: bool
    has_key: bool
    api_key_hint: str | None = None
    status: SearchToolStatus
    is_enabled: bool
    last_test_at: datetime | None = None
    last_latency_ms: int | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class SearchToolProviderOut(BaseModel):
    provider_type: str
    name: str
    default_endpoint: str
    requires_key: bool
    apply_url: str
    apply_text: str
    description: str
    endpoint_placeholder: str


class SearchToolsResponse(BaseModel):
    items: list[SearchToolOut]
    providers: list[SearchToolProviderOut]


class SearchToolCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_type: SearchToolProviderType
    name: str | None = Field(None, min_length=1, max_length=100)
    endpoint: str | None = Field(None, max_length=500)
    api_key: str | None = Field(None, max_length=1024)


class SearchToolUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=100)
    endpoint: str | None = Field(None, max_length=500)
    api_key: str | None = Field(None, max_length=1024)
    status: Literal["UNTESTED", "DISABLED"] | None = None


class SearchToolTestResultOut(BaseModel):
    ok: bool
    latency_ms: int
    message: str


class SearchToolTestResponse(BaseModel):
    result: SearchToolTestResultOut
    snapshot: SearchToolsResponse
