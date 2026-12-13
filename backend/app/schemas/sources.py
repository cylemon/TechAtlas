from __future__ import annotations

from pydantic import BaseModel


class SourceFavoriteUpdate(BaseModel):
    saved: bool


class SourceFavoriteOut(BaseModel):
    source_id: str
    saved_by_user: bool
    retention_state: str


class SourceDeleteOut(BaseModel):
    source_id: str
    deleted: bool
    deleted_processing_count: int = 0
    candidate_reference_count: int = 0
