from __future__ import annotations

import math
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.ontology import EntityType, ExtractionRelationType

GraphStatus = Literal["VERIFIED", "REJECTED"]


class GraphDomainOut(BaseModel):
    id: str
    name: str
    entity_count: int


class GraphNodeOut(BaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    entity_type: str
    is_custom: bool
    custom_label: str | None = None
    custom_definition: str | None = None
    is_inferred: bool
    inference_rationale: str | None = None
    proposed_by: str = "MIGRATION"
    is_orphan: bool
    is_root: bool = False
    status: str
    confidence_score: float
    self_consistency: float | None = None
    evidence_grounding: float | None = None
    ontology_alignment: float | None = None
    degree: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class GraphEdgeOut(BaseModel):
    id: str
    source_entity_id: str
    target_entity_id: str
    relation_type: str
    is_custom: bool
    custom_label: str | None = None
    custom_definition: str | None = None
    is_inferred: bool
    inference_rationale: str | None = None
    proposed_by: str = "MIGRATION"
    superseded_by_relation_id: str | None = None
    superseded_at: str | None = None
    status: str
    confidence_score: float
    self_consistency: float | None = None
    evidence_grounding: float | None = None
    ontology_alignment: float | None = None
    created_at: str | None = None
    updated_at: str | None = None


class GraphRelinkInput(BaseModel):
    domain_id: str = Field(
        ...,
        min_length=1,
        description="需要重算关系图的目标领域。",
    )
    entity_ids: list[str] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "可选；提供后只复核这些节点的一跳邻域。"
            "省略时复核整个领域的已验证关系。"
        ),
    )

    @field_validator("domain_id")
    @classmethod
    def _strip_domain_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("domain_id 不能为空字符串。")
        return stripped

    @field_validator("entity_ids")
    @classmethod
    def _clean_entity_ids(
        cls, value: list[str]
    ) -> list[str]:
        return list(
            dict.fromkeys(
                item.strip()
                for item in value
                if item.strip()
            )
        )


class GraphRelinkOut(BaseModel):
    job_id: str | None = None
    status: str
    job_type: str = "GRAPH_BRIDGE"
    domain_id: str
    scope: Literal["DOMAIN", "NEIGHBORHOOD"]
    queued: bool = True
    entity_count: int = 0


class GraphEntityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=200)
    entity_type: EntityType | None = None
    aliases: list[str] | None = None
    custom_label: str | None = None
    custom_definition: str | None = None
    expected_updated_at: str | None = Field(
        None,
        description=(
            "可选；详情加载时的 updated_at，用于检测并发修改。"
        ),
    )

    @model_validator(mode="after")
    def _check_any_editable_field(self) -> GraphEntityPatch:
        editable = self.model_fields_set & {
            "name",
            "entity_type",
            "aliases",
            "custom_label",
            "custom_definition",
        }
        if not editable:
            raise ValueError("至少提供一项要修改的实体属性。")
        return self


class GraphRelationPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_type: ExtractionRelationType | None = None
    custom_label: str | None = None
    custom_definition: str | None = None
    expected_updated_at: str | None = Field(
        None,
        description=(
            "可选；详情加载时的 updated_at，用于检测并发修改。"
        ),
    )

    @model_validator(mode="after")
    def _check_any_editable_field(self) -> GraphRelationPatch:
        editable = self.model_fields_set & {
            "relation_type",
            "custom_label",
            "custom_definition",
        }
        if not editable:
            raise ValueError("至少提供一项要修改的关系属性。")
        return self


class GraphEditOut(BaseModel):
    target_id: str
    target_type: Literal["ENTITY", "RELATION"]
    changes: list[dict] = Field(default_factory=list)
    updated_at: str


class GraphLegendItemOut(BaseModel):
    key: str
    label: str


class GraphLegendOut(BaseModel):
    entity_types: list[GraphLegendItemOut]
    edge_kinds: list[GraphLegendItemOut]


MAX_GRAPH_POSITIONS = 5000
MAX_GRAPH_COORDINATE = 1_000_000.0


class GraphNodePosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float

    @field_validator("x", "y")
    @classmethod
    def _finite_coordinate(cls, value: float) -> float:
        if (
            not math.isfinite(value)
            or abs(value) > MAX_GRAPH_COORDINATE
        ):
            raise ValueError("节点坐标必须是有限且合理的数值。")
        return value


class GraphPositionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_id: str = Field(..., min_length=1)
    positions: dict[str, GraphNodePosition] = Field(
        default_factory=dict
    )

    @field_validator("domain_id")
    @classmethod
    def _strip_domain_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("domain_id 不能为空字符串。")
        return stripped

    @field_validator("positions")
    @classmethod
    def _limit_positions(
        cls, value: dict[str, GraphNodePosition]
    ) -> dict[str, GraphNodePosition]:
        if len(value) > MAX_GRAPH_POSITIONS:
            raise ValueError("保存的节点位置过多。")
        if any(
            not entity_id or len(entity_id) > 200
            for entity_id in value
        ):
            raise ValueError("实体 ID 不合法。")
        return value


class GraphPositionsOut(BaseModel):
    domain_id: str
    positions: dict[str, GraphNodePosition] = Field(
        default_factory=dict
    )
    updated_at: str | None = None


class GraphOut(BaseModel):
    domain_id: str | None = None
    domain_name: str | None = None
    domains: list[GraphDomainOut] = Field(default_factory=list)
    nodes: list[GraphNodeOut] = Field(default_factory=list)
    edges: list[GraphEdgeOut] = Field(default_factory=list)
    orphan_count: int = 0
    superseded_edge_count: int = 0
    legend: GraphLegendOut


class GraphSearchItemOut(BaseModel):
    entity_id: str
    name: str
    entity_type: str
    is_custom: bool
    custom_label: str | None = None
    domain_id: str
    status: str
    similarity_score: float
    match_type: Literal["vector", "name"]
    degree: int
    confidence_score: float
    is_inferred: bool
    is_orphan: bool
    proposed_by: str = "MIGRATION"


class GraphSearchOut(BaseModel):
    query: str
    domain_id: str | None = None
    items: list[GraphSearchItemOut] = Field(default_factory=list)
    degraded: bool
    mode: Literal["vector", "name_fallback"]
    note: str | None = None
    truncated: bool


class DomainBriefOut(BaseModel):
    id: str
    name: str


class EntityBriefOut(BaseModel):
    id: str
    name: str
    entity_type: str
    is_custom: bool
    custom_label: str | None = None
    status: str
    is_inferred: bool
    proposed_by: str = "MIGRATION"


class RelationSummaryOut(BaseModel):
    id: str
    source_entity_id: str
    target_entity_id: str
    source_name: str | None = None
    target_name: str | None = None
    relation_type: str
    is_custom: bool
    custom_label: str | None = None
    is_inferred: bool
    proposed_by: str = "MIGRATION"
    superseded_by_relation_id: str | None = None
    status: str
    confidence_score: float


class SourceBriefOut(BaseModel):
    id: str
    source_kind: str
    external_id: str | None = None
    title: str | None = None
    url: str | None = None
    published_at: str | None = None
    fetched_at: str | None = None
    retention_state: str = "ACTIVE"
    saved_by_user: bool = False


class EvidenceLinkDetailOut(BaseModel):
    id: str
    target_type: str
    target_id: str
    source_id: str
    evidence_quote: str | None = None
    verification_url: str | None = None
    source: SourceBriefOut | None = None


class EntityDetailOut(BaseModel):
    entity: GraphNodeOut
    domain: DomainBriefOut
    evidence_links: list[EvidenceLinkDetailOut] = Field(
        default_factory=list
    )
    relations: list[RelationSummaryOut] = Field(default_factory=list)


class RelationDetailOut(BaseModel):
    relation: GraphEdgeOut
    source_entity: EntityBriefOut
    target_entity: EntityBriefOut
    domain: DomainBriefOut
    evidence_links: list[EvidenceLinkDetailOut] = Field(
        default_factory=list
    )
