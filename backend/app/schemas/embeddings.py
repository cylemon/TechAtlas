from __future__ import annotations

from pydantic import BaseModel, Field


class EmbeddingSelectionRequest(BaseModel):
    provider_id: str = Field(min_length=1, max_length=100)
    model_id: str = Field(min_length=1, max_length=200)


class EmbeddingStatusOut(BaseModel):
    configured: bool
    provider_id: str | None = None
    model_id: str | None = None
    provider_name: str | None = None
    dimension: int | None = None
    indexed_entity_count: int
    total_entity_count: int
    pending_entity_count: int
    last_indexed_at: str | None = None
    last_error: str | None = None
