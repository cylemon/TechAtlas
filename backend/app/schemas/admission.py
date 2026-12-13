from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeEvidenceLinkOut(BaseModel):
    quote: str | None = None
    source_title: str | None = None
    source_url: str | None = None


class KnowledgeReferenceOut(BaseModel):
    title: str | None = None
    url: str | None = None
    snippet: str | None = None


class KnowledgeIntegrationOut(BaseModel):
    status: str = "NOT_STARTED"
    preview: dict | None = None
    error_message: str | None = None
    attempts: int = 0
    generated_at: str | None = None


class KnowledgeCandidateOut(BaseModel):
    kind: Literal["ENTITY", "RELATION"]
    id: str
    # New clients group by domain; the domain-scoped endpoint still returns
    # the same field for convenience.
    domain_id: str | None = None
    domain_name: str | None = None
    status: str = "PENDING_CONFIRMATION"
    trust: Literal["FACT", "INFERRED"] = "INFERRED"
    judgment_id: str | None = None
    judgment: dict | None = None
    name: str | None = None
    entity_type: str | None = None
    custom_label: str | None = None
    custom_definition: str | None = None
    aliases: list[str] = Field(default_factory=list)
    source_entity_id: str | None = None
    target_entity_id: str | None = None
    source_name: str | None = None
    target_name: str | None = None
    source_status: str | None = None
    target_status: str | None = None
    source_is_existing: bool = False
    target_is_existing: bool = False
    anchor_names: list[str] = Field(default_factory=list)
    pending_relation_count: int = 0
    relation_type: str | None = None
    confidence_score: float = 0.0
    evidence_count: int = 0
    evidence_quotes: list[str] = Field(default_factory=list)
    evidence_links: list[KnowledgeEvidenceLinkOut] = Field(
        default_factory=list
    )
    references: list[KnowledgeReferenceOut] = Field(
        default_factory=list
    )
    inline_issues: list[str] = Field(default_factory=list)
    integration: KnowledgeIntegrationOut | None = None
    created_at: str | None = None


class KnowledgeCandidateListOut(BaseModel):
    domain_id: str | None = None
    items: list[KnowledgeCandidateOut] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)


class KnowledgeItemDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_type: Literal["ENTITY", "RELATION"]
    item_id: str = Field(min_length=1, max_length=64)
    mode: Literal["INTEGRATE", "ORPHAN_ONLY"] = "INTEGRATE"
    accepted_proposal_ids: list[str] | None = None


class KnowledgeDecisionInput(BaseModel):
    entity_ids: list[str] = Field(default_factory=list)
    relation_ids: list[str] = Field(default_factory=list)
    decisions: list[KnowledgeItemDecisionInput] = Field(
        default_factory=list
    )


class KnowledgeAcceptOut(BaseModel):
    accepted_entity_ids: list[str] = Field(default_factory=list)
    accepted_relation_ids: list[str] = Field(default_factory=list)
    co_proposed_entity_ids: list[str] = Field(
        default_factory=list
    )
    created_entity_ids: list[str] = Field(default_factory=list)
    created_relation_ids: list[str] = Field(default_factory=list)
    replacement_relation_ids: list[str] = Field(
        default_factory=list
    )
    replaced_relation_ids: list[str] = Field(default_factory=list)
    integration_results: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    bridge_job_id: str | None = None
    bridge_entity_count: int = 0
    relink_job_id: str | None = None


class KnowledgeRejectOut(BaseModel):
    rejected_entity_ids: list[str] = Field(default_factory=list)
    rejected_relation_ids: list[str] = Field(default_factory=list)


class KnowledgeCandidatePatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=200)
    aliases: list[str] | None = None
    entity_type: str | None = Field(None, max_length=40)
    relation_type: str | None = Field(None, max_length=40)
    custom_label: str | None = Field(None, max_length=12)
    custom_definition: str | None = Field(None, max_length=2000)
    integration_preview: dict | None = None


class KnowledgeIntegrationRetryOut(BaseModel):
    item_type: Literal["ENTITY", "RELATION"]
    item_id: str
    job_id: str | None = None
    status: str = "REINTEGRATING"


class ProposalJudgmentOut(BaseModel):
    judgment_id: str
    proposal_kind: str
    origin: str
    trust_mode: str
    target_domain_id: str | None = None
    origin_session_id: str | None = None
    normalized_key: str = ""
    proposed_name: str = ""
    payload: dict = Field(default_factory=dict)
    user_evidence: dict = Field(default_factory=dict)
    web_verification: dict = Field(default_factory=dict)
    status: str
    verdict: str | None = None
    reasons: list[str] = Field(default_factory=list)
    related_domain_id: str | None = None
    related_candidate_id: str | None = None
    related_judgment_id: str | None = None
    validation: dict = Field(default_factory=dict)
    pending_item_id: str | None = None
    judged_at: str | None = None
    expires_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ProposalJudgmentRetryOut(BaseModel):
    judgment_id: str
    status: str = "JUDGING"
    job_id: str | None = None
