from __future__ import annotations

from app.capabilities.builtin import (
    FetchDueSourcesCapability,
    ResolveOrphansCapability,
    RunExtractionCapability,
    WebSearchCapability,
)
from app.capabilities.enrichment import (
    ExecuteDomainEnrichmentCapability,
    ProposeDomainEnrichmentCapability,
)
from app.capabilities.graph_edits import ExecuteGraphEditCapability
from app.capabilities.proposals import (
    ProposeDomainCapability,
    ProposeKnowledgeCapability,
)
from app.capabilities.registry import CapabilityRegistry
from app.proposals.pipeline import ProposalPipeline
from app.services.candidates import CandidateService


def build_capability_registry(
    candidate_service: CandidateService | None = None,
    proposal_pipeline: ProposalPipeline | None = None,
) -> CapabilityRegistry:
    registry = CapabilityRegistry()
    registry.register(WebSearchCapability())
    registry.register(
        ProposeDomainCapability(proposal_pipeline)
    )
    registry.register(
        ProposeKnowledgeCapability(proposal_pipeline)
    )
    # Kept one release to drain historical AWAITING_CONFIRMATION cards.
    registry.register(ExecuteGraphEditCapability())
    registry.register(ProposeDomainEnrichmentCapability())
    registry.register(ExecuteDomainEnrichmentCapability())
    registry.register(FetchDueSourcesCapability())
    registry.register(RunExtractionCapability())
    registry.register(ResolveOrphansCapability())
    return registry
