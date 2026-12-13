from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

QueryAdapterType = Literal[
    "ARXIV", "SEMANTIC_SCHOLAR", "GITHUB_TOPIC"
]


class SourceQuerySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_type: QueryAdapterType
    query: str = Field(..., min_length=1, max_length=1000)
    adapter_config: dict = Field(default_factory=dict)
    rationale: str = Field("", max_length=500)

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("查询不能为空。")
        return cleaned


class SourceQueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    queries: list[SourceQuerySpec] = Field(default_factory=list)
    rationale: str = Field("", max_length=1000)
