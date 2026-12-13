from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

PROPOSAL_KINDS = ("DOMAIN", "ENTITY", "RELATION")
PROPOSAL_ORIGINS = ("CONVERSATION", "SCOUT", "EXTRACTION")
TRUST_MODES = ("DECLARED", "EVIDENCE_GATED")
JUDGMENT_STATUSES = (
    "JUDGING",
    "ACCEPTED",
    "REJECTED",
    "NEEDS_FIX",
    "RECLASSIFIED",
    "FAILED",
    "EXPIRED",
)
CANDIDATE_STATUSES = (
    "PENDING_CONFIRMATION",
    "PROMOTED",
    "DELETED",
)
INTEGRATION_STATUSES = (
    "NOT_STARTED",
    "RUNNING",
    "READY",
    "FAILED",
    "REINTEGRATING",
    "ACCEPTED",
    "DELETED",
)
WEB_VERIFICATION_STATUSES = (
    "SKIPPED_UNCONFIGURED",
    "SKIPPED_DISABLED",
    "FAILED",
    "NO_RESULTS",
    "REFERENCES_ONLY",
    "EVIDENCE_FOUND",
)

ProposalKind = Literal["DOMAIN", "ENTITY", "RELATION"]
ProposalOrigin = Literal["CONVERSATION", "SCOUT", "EXTRACTION"]
TrustMode = Literal["DECLARED", "EVIDENCE_GATED"]
JudgmentStatus = Literal[
    "JUDGING",
    "ACCEPTED",
    "REJECTED",
    "NEEDS_FIX",
    "RECLASSIFIED",
    "FAILED",
    "EXPIRED",
]
CandidateStatus = Literal["PENDING_CONFIRMATION", "PROMOTED", "DELETED"]
IntegrationStatus = Literal[
    "NOT_STARTED",
    "RUNNING",
    "READY",
    "FAILED",
    "REINTEGRATING",
    "ACCEPTED",
    "DELETED",
]
WebVerificationStatus = Literal[
    "SKIPPED_UNCONFIGURED",
    "SKIPPED_DISABLED",
    "FAILED",
    "NO_RESULTS",
    "REFERENCES_ONLY",
    "EVIDENCE_FOUND",
]


@dataclass
class UserEvidence:
    source_url: str | None = None
    title: str | None = None
    quote: str | None = None
    source_text: str | None = None

    def as_dict(self) -> dict:
        return {
            "source_url": self.source_url,
            "title": self.title,
            "quote": self.quote,
            "source_text": self.source_text,
        }

    @classmethod
    def from_dict(cls, value: dict | None) -> UserEvidence | None:
        if not isinstance(value, dict):
            return None
        evidence = cls(
            source_url=_clean_optional(value.get("source_url")),
            title=_clean_optional(value.get("title")),
            quote=_clean_optional(value.get("quote")),
            source_text=_clean_optional(value.get("source_text")),
        )
        if not any(
            (
                evidence.source_url,
                evidence.title,
                evidence.quote,
                evidence.source_text,
            )
        ):
            return None
        return evidence


@dataclass
class EntityProposal:
    name: str
    entity_type: str
    aliases: list[str] = field(default_factory=list)
    definition: str | None = None
    custom_label: str | None = None
    custom_definition: str | None = None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "entity_type": self.entity_type,
            "aliases": list(self.aliases),
            "definition": self.definition,
            "custom_label": self.custom_label,
            "custom_definition": self.custom_definition,
        }


@dataclass
class RelationProposal:
    source_name: str
    relation_type: str
    target_name: str
    custom_label: str | None = None
    custom_definition: str | None = None

    def as_dict(self) -> dict:
        return {
            "source_name": self.source_name,
            "relation_type": self.relation_type,
            "target_name": self.target_name,
            "custom_label": self.custom_label,
            "custom_definition": self.custom_definition,
        }


@dataclass
class DomainProposalRequest:
    name: str
    origin: ProposalOrigin = "CONVERSATION"
    user_intent: str | None = None
    aliases: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    rationale: str | None = None
    origin_session_id: str | None = None
    origin_domain_id: str | None = None
    supporting_source_ids: list[str] = field(default_factory=list)
    cross_domain_scenario: str | None = None
    recommendation_level: str = "EXPLORATORY"
    scout_confidence: float | None = None
    scout_rationale: str | None = None
    scout_evidence: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "origin": self.origin,
            "user_intent": self.user_intent,
            "aliases": list(self.aliases),
            "keywords": list(self.keywords),
            "rationale": self.rationale,
            "origin_session_id": self.origin_session_id,
            "origin_domain_id": self.origin_domain_id,
            "supporting_source_ids": list(self.supporting_source_ids),
            "cross_domain_scenario": self.cross_domain_scenario,
            "recommendation_level": self.recommendation_level,
            "scout_confidence": self.scout_confidence,
            "scout_rationale": self.scout_rationale,
            "scout_evidence": list(self.scout_evidence),
        }


@dataclass
class KnowledgeProposalRequest:
    kind: Literal["ENTITY", "RELATION"]
    origin: ProposalOrigin = "CONVERSATION"
    domain_id: str | None = None
    domain_name: str | None = None
    entity: EntityProposal | None = None
    relation: RelationProposal | None = None
    co_proposed_entities: list[EntityProposal] = field(
        default_factory=list
    )
    user_evidence: UserEvidence | None = None
    rationale: str | None = None
    origin_session_id: str | None = None
    evidence_source_id: str | None = None
    evidence_quote: str | None = None
    evidence_source_excerpt: str | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "origin": self.origin,
            "domain_id": self.domain_id,
            "domain_name": self.domain_name,
            "entity": self.entity.as_dict() if self.entity else None,
            "relation": (
                self.relation.as_dict() if self.relation else None
            ),
            "co_proposed_entities": [
                item.as_dict() for item in self.co_proposed_entities
            ],
            "user_evidence": (
                self.user_evidence.as_dict()
                if self.user_evidence
                else None
            ),
            "rationale": self.rationale,
            "origin_session_id": self.origin_session_id,
            "evidence_source_id": self.evidence_source_id,
            "evidence_quote": self.evidence_quote,
            "evidence_source_excerpt": self.evidence_source_excerpt,
        }


@dataclass
class ProposalReceipt:
    status: str
    judgment_id: str | None = None
    judgment_status: str | None = None
    candidate_id: str | None = None
    item_ids: list[str] = field(default_factory=list)
    trust: str | None = None
    web_verification: dict = field(default_factory=dict)
    integration_status: str | None = None
    message: str = ""
    reasons: list[str] = field(default_factory=list)
    duplicate_hints: list[dict] = field(default_factory=list)
    related: dict = field(default_factory=dict)
    degraded: bool = False

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "judgment_id": self.judgment_id,
            "judgment_status": self.judgment_status,
            "candidate_id": self.candidate_id,
            "item_ids": list(self.item_ids),
            "trust": self.trust,
            "web_verification": dict(self.web_verification),
            "integration_status": self.integration_status,
            "message": self.message,
            "reasons": list(self.reasons),
            "duplicate_hints": list(self.duplicate_hints),
            "related": dict(self.related),
            "degraded": self.degraded,
        }


def _clean_optional(value: object) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(str(value).split()).strip()
    return cleaned or None
