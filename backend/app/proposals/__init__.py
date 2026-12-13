"""Unified domain/knowledge proposal lifecycle.

The package is intentionally side-effect free on import: the Phase-1 core
services are not wired into the application until the candidate centers are
switched over. Existing code keeps using its current paths meanwhile.
"""

from app.proposals.types import (
    CANDIDATE_STATUSES,
    INTEGRATION_STATUSES,
    JUDGMENT_STATUSES,
    PROPOSAL_KINDS,
    PROPOSAL_ORIGINS,
    DomainProposalRequest,
    EntityProposal,
    KnowledgeProposalRequest,
    ProposalReceipt,
    RelationProposal,
    UserEvidence,
)

__all__ = [
    "CANDIDATE_STATUSES",
    "INTEGRATION_STATUSES",
    "JUDGMENT_STATUSES",
    "PROPOSAL_KINDS",
    "PROPOSAL_ORIGINS",
    "DomainProposalRequest",
    "EntityProposal",
    "KnowledgeProposalRequest",
    "ProposalReceipt",
    "RelationProposal",
    "UserEvidence",
]
