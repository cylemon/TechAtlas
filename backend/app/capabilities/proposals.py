from __future__ import annotations

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.capabilities.base import (
    Capability,
    CapabilityContext,
    CapabilitySpec,
)
from app.normalization import normalize_name
from app.proposals.pipeline import ProposalPipeline
from app.proposals.types import (
    DomainProposalRequest,
    EntityProposal,
    KnowledgeProposalRequest,
    RelationProposal,
    UserEvidence,
)


class ProposeDomainInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_name: str = Field(..., min_length=1, max_length=200)
    user_intent: str | None = Field(None, max_length=4000)
    aliases: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    rationale: str = Field(default="", max_length=2000)
    allow_similar: bool = False
    similarity_override_reason: str | None = Field(
        None, max_length=1000
    )

    @field_validator("candidate_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("候选领域名不能为空。")
        return cleaned

    @model_validator(mode="after")
    def _require_override_reason(self) -> ProposeDomainInput:
        if self.allow_similar and not (
            self.similarity_override_reason or ""
        ).strip():
            raise ValueError(
                "使用 allow_similar 时必须填写 similarity_override_reason。"
            )
        return self


class ProposeDomainCapability(Capability):
    spec = CapabilitySpec(
        name="propose_domain",
        description=(
            "为用户想持续关注的方向提交领域提案。系统会先做归一化查重、"
            "联网核验与领域判断；只有判断通过才会出现在候选领域，"
            "不会创建正式领域，也不生成 Action。若返回 EXISTING_*，"
            "不得声称已创建；若返回 SIMILAR_DOMAIN，必须先询问用户，"
            "用户明确坚持后才能带 allow_similar 和理由重试。"
        ),
        input_model=ProposeDomainInput,
        triggers=frozenset({"AGENT"}),
        effect="PROPOSE",
        execution="SYNC",
        timeout_sec=30.0,
        ui_renderer=None,
    )

    def __init__(self, pipeline: ProposalPipeline | None) -> None:
        self._pipeline = pipeline

    async def run(
        self,
        ctx: CapabilityContext,
        payload: ProposeDomainInput,
    ) -> dict:
        if self._pipeline is None:
            return {
                "error": "提案服务未启用。",
                "degraded": True,
            }
        receipt = await self._pipeline.submit_domain(
            DomainProposalRequest(
                name=payload.candidate_name,
                origin="CONVERSATION",
                user_intent=payload.user_intent,
                aliases=[
                    str(value).strip()
                    for value in payload.aliases
                    if str(value).strip()
                ][:20],
                keywords=[
                    str(value).strip()
                    for value in payload.keywords
                    if str(value).strip()
                ][:30],
                rationale=payload.rationale.strip() or None,
                origin_session_id=ctx.session_id,
            ),
            allow_similar=payload.allow_similar,
            similarity_override_reason=(
                payload.similarity_override_reason
            ),
        )
        data = receipt.as_dict()
        data.setdefault("degraded", False)
        return data


EntityType = Literal[
    "CONCEPT",
    "TECHNIQUE",
    "TOOL",
    "APPLICATION",
    "BENCHMARK",
    "CUSTOM_ENTITY",
]
RelationType = Literal[
    "DEPENDS_ON",
    "OPTIMIZES",
    "COMBINES_WITH",
    "EVOLVES_FROM",
    "APPLIES_TO",
    "EVALUATED_ON",
    "IS_A",
    "PART_OF",
    "USES",
    "CUSTOM_RELATION",
]


class KnowledgeEntityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    entity_type: EntityType = "CONCEPT"
    aliases: list[str] = Field(default_factory=list)
    definition: str | None = Field(None, max_length=4000)
    custom_label: str | None = Field(None, max_length=12)
    custom_definition: str | None = Field(None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = " ".join(value.split()).strip()
        if not cleaned or not normalize_name(cleaned):
            raise ValueError("实体名称不能为空或包含无效字符。")
        return cleaned

    @field_validator("aliases")
    @classmethod
    def _clean_aliases(cls, values: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for raw in values:
            alias = " ".join(str(raw).split()).strip()
            key = alias.casefold()
            if not alias or key in seen:
                continue
            seen.add(key)
            result.append(alias[:200])
            if len(result) >= 20:
                break
        return result

    @model_validator(mode="after")
    def _check_custom_entity(self) -> KnowledgeEntityInput:
        if self.entity_type == "CUSTOM_ENTITY":
            if not (self.custom_label or "").strip():
                raise ValueError(
                    "CUSTOM_ENTITY 必须提供 custom_label。"
                )
            if not (self.custom_definition or "").strip():
                raise ValueError(
                    "CUSTOM_ENTITY 必须提供 custom_definition。"
                )
        else:
            self.custom_label = None
            self.custom_definition = None
        return self


class KnowledgeRelationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_name: str = Field(..., min_length=1, max_length=200)
    relation_type: RelationType
    target_name: str = Field(..., min_length=1, max_length=200)
    custom_label: str | None = Field(None, max_length=12)
    custom_definition: str | None = Field(None, max_length=2000)

    @field_validator("source_name", "target_name")
    @classmethod
    def _strip_endpoint(cls, value: str) -> str:
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("关系端点名称不能为空。")
        return cleaned

    @model_validator(mode="after")
    def _check_relation(self) -> KnowledgeRelationInput:
        if normalize_name(self.source_name) == normalize_name(
            self.target_name
        ):
            raise ValueError(
                "关系的起点与终点不能是同一实体。"
            )
        if self.relation_type == "CUSTOM_RELATION":
            if not (self.custom_label or "").strip():
                raise ValueError(
                    "CUSTOM_RELATION 必须提供 custom_label。"
                )
            if not (self.custom_definition or "").strip():
                raise ValueError(
                    "CUSTOM_RELATION 必须提供 custom_definition。"
                )
        else:
            self.custom_label = None
            self.custom_definition = None
        return self


class KnowledgeEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_url: str | None = Field(None, max_length=2000)
    title: str | None = Field(None, max_length=300)
    quote: str | None = Field(None, max_length=4000)
    source_text: str | None = Field(None, max_length=20000)


class ProposeKnowledgeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_id: str | None = Field(
        None,
        description=(
            "目标领域 ID；省略时使用当前打开的领域。"
        ),
    )
    domain_name: str | None = Field(
        None,
        description=(
            "目标领域名称或别名；仅在无法使用当前领域时填写。"
        ),
    )
    kind: Literal["ENTITY", "RELATION"]
    entity: KnowledgeEntityInput | None = None
    relation: KnowledgeRelationInput | None = None
    co_proposed_entities: list[KnowledgeEntityInput] = Field(
        default_factory=list,
        max_length=10,
        description=(
            "关系提案中本次一并提议的端点实体；"
            "端点已存在或已是候选时留空。"
        ),
    )
    user_evidence: KnowledgeEvidenceInput | None = None
    rationale: str = Field("", max_length=2000)

    @field_validator("domain_id", "domain_name")
    @classmethod
    def _strip_domain_ref(cls, value: str | None) -> str | None:
        cleaned = " ".join((value or "").split()).strip()
        return cleaned or None

    @model_validator(mode="after")
    def _check_kind_payload(self) -> ProposeKnowledgeInput:
        if self.kind == "ENTITY":
            if self.entity is None:
                raise ValueError(
                    "ENTITY 提案必须提供 entity。"
                )
            if self.relation is not None:
                raise ValueError(
                    "ENTITY 提案不能同时提供 relation。"
                )
            if self.co_proposed_entities:
                raise ValueError(
                    "ENTITY 提案不能提供 co_proposed_entities。"
                )
        else:
            if self.relation is None:
                raise ValueError(
                    "RELATION 提案必须提供 relation。"
                )
            if self.entity is not None:
                raise ValueError(
                    "RELATION 提案不能同时提供 entity。"
                )
        return self


class ProposeKnowledgeCapability(Capability):
    spec = CapabilitySpec(
        name="propose_knowledge",
        description=(
            "当用户明确要求把技术实体或关系加入某个领域，或提供论文链接、"
            "技术情报、事实陈述并要求入库时调用。系统会先做归一化查重、"
            "对话来源的联网核验与知识判断；只有判断通过才创建候选知识并"
            "立即生成整合预览，不创建 Action，也不直接写图。用户证据可选，"
            "只有能逐字锚定的原文才标记为事实，否则为 AI 推断。未指定领域"
            "时使用当前打开的领域；返回 EXISTING 时不得声称已创建。"
        ),
        input_model=ProposeKnowledgeInput,
        triggers=frozenset({"AGENT"}),
        effect="PROPOSE",
        timeout_sec=45.0,
        ui_renderer=None,
    )

    def __init__(self, pipeline: ProposalPipeline | None) -> None:
        self._pipeline = pipeline

    async def run(
        self,
        ctx: CapabilityContext,
        payload: ProposeKnowledgeInput,
    ) -> dict:
        if self._pipeline is None:
            return {
                "error": "提案服务未启用。",
                "degraded": True,
            }
        domain_id = payload.domain_id or ctx.domain_id
        if not domain_id and not payload.domain_name:
            return {
                "status": "NEEDS_FIX",
                "message": (
                    "请先指定目标领域，或打开一个领域后重试。"
                ),
                "degraded": False,
            }
        receipt = await self._pipeline.submit_knowledge(
            KnowledgeProposalRequest(
                kind=payload.kind,
                origin="CONVERSATION",
                domain_id=domain_id,
                domain_name=payload.domain_name,
                entity=(
                    EntityProposal(
                        name=payload.entity.name,
                        entity_type=payload.entity.entity_type,
                        aliases=payload.entity.aliases,
                        definition=payload.entity.definition,
                        custom_label=payload.entity.custom_label,
                        custom_definition=(
                            payload.entity.custom_definition
                        ),
                    )
                    if payload.entity
                    else None
                ),
                relation=(
                    RelationProposal(
                        source_name=(
                            payload.relation.source_name
                        ),
                        relation_type=(
                            payload.relation.relation_type
                        ),
                        target_name=(
                            payload.relation.target_name
                        ),
                        custom_label=(
                            payload.relation.custom_label
                        ),
                        custom_definition=(
                            payload.relation.custom_definition
                        ),
                    )
                    if payload.relation
                    else None
                ),
                co_proposed_entities=[
                    EntityProposal(
                        name=item.name,
                        entity_type=item.entity_type,
                        aliases=item.aliases,
                        definition=item.definition,
                        custom_label=item.custom_label,
                        custom_definition=item.custom_definition,
                    )
                    for item in payload.co_proposed_entities
                ],
                user_evidence=(
                    UserEvidence(
                        source_url=(
                            payload.user_evidence.source_url
                        ),
                        title=payload.user_evidence.title,
                        quote=payload.user_evidence.quote,
                        source_text=(
                            payload.user_evidence.source_text
                        ),
                    )
                    if payload.user_evidence
                    else None
                ),
                rationale=payload.rationale.strip() or None,
                origin_session_id=ctx.session_id,
            ),
            selection=ctx.selection,
        )
        data = receipt.as_dict()
        data.setdefault("degraded", False)
        return data
