from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.capabilities.registry import CapabilityRegistry, ToolRegistry
from app.config import Settings
from app.ingestion.service import DataSourceService
from app.providers.router import ProviderRouter
from app.providers.service import ProviderService
from app.search.service import SearchToolService
from app.services.atlas import (
    ActiveActionRegistry,
    ActiveChatRegistry,
    AtlasSessionService,
)
from app.services.background_jobs import BackgroundJobService
from app.services.briefings import BriefingQueryService
from app.services.candidates import CandidateService
from app.services.configs import SystemConfigService
from app.services.domain_name_review import DomainNameReviewService
from app.services.domain_provisioning import DomainProvisioningService
from app.services.domains import DomainService
from app.services.embeddings import EmbeddingService
from app.services.execution_runs import ExecutionRunService
from app.services.graph import GraphService
from app.services.graph_edit import GraphEditService
from app.services.graph_search import GraphSearchService
from app.services.knowledge_candidates import (
    KnowledgeCandidateService,
)
from app.services.proposal_judgments import (
    ProposalJudgmentService,
)
from app.services.retention import RetentionService
from app.services.source_rejection_service import (
    SourceRejectionService,
)
from app.services.tool_usage import ToolUsageService
from app.workflows.domain_refresh import DomainRefreshService
from app.workflows.graph_completion import GraphCompletionService
from app.workflows.source_management import SourceManagementService


def get_provider_service(request: Request) -> ProviderService:
    return request.app.state.provider_service


def get_provider_router(request: Request) -> ProviderRouter:
    return request.app.state.provider_router


def get_search_tool_service(request: Request) -> SearchToolService:
    return request.app.state.search_tool_service


def get_background_job_service(request: Request) -> BackgroundJobService:
    return request.app.state.background_job_service


def get_briefing_query_service(
    request: Request,
) -> BriefingQueryService:
    return request.app.state.briefing_query_service


def get_capability_registry(request: Request) -> CapabilityRegistry:
    return request.app.state.capability_registry


def get_tool_registry(request: Request) -> ToolRegistry:
    return request.app.state.tool_registry


def get_atlas_session_service(request: Request) -> AtlasSessionService:
    return request.app.state.atlas_session_service


def get_active_chat_registry(request: Request) -> ActiveChatRegistry:
    return request.app.state.active_chat_registry


def get_active_action_registry(request: Request) -> ActiveActionRegistry:
    return request.app.state.active_action_registry


def get_data_source_service(request: Request) -> DataSourceService:
    return request.app.state.data_source_service


def get_system_config_service(request: Request) -> SystemConfigService:
    return request.app.state.system_config_service


def get_domain_service(request: Request) -> DomainService:
    return request.app.state.domain_service


def get_domain_name_review_service(
    request: Request,
) -> DomainNameReviewService:
    return request.app.state.domain_name_review_service


def get_knowledge_candidate_service(
    request: Request,
) -> KnowledgeCandidateService:
    return request.app.state.knowledge_candidate_service


def get_proposal_judgment_service(
    request: Request,
) -> ProposalJudgmentService:
    return request.app.state.proposal_judgment_service


def get_graph_service(request: Request) -> GraphService:
    return request.app.state.graph_service


def get_graph_search_service(request: Request) -> GraphSearchService:
    return request.app.state.graph_search_service


def get_graph_edit_service(request: Request) -> GraphEditService:
    return request.app.state.graph_edit_service


def get_candidate_service(request: Request) -> CandidateService:
    return request.app.state.candidate_service


def get_domain_provisioning_service(
    request: Request,
) -> DomainProvisioningService:
    return request.app.state.domain_provisioning_service


def get_retention_service(request: Request) -> RetentionService:
    return request.app.state.retention_service


def get_source_rejection_service(
    request: Request,
) -> SourceRejectionService:
    return request.app.state.source_rejection_service


def get_tool_usage_service(request: Request) -> ToolUsageService:
    return request.app.state.tool_usage_service


def get_execution_run_service(
    request: Request,
) -> ExecutionRunService:
    return request.app.state.execution_run_service


def get_embedding_service(request: Request) -> EmbeddingService:
    return request.app.state.embedding_service


def get_domain_refresh_service(request: Request) -> DomainRefreshService:
    return request.app.state.domain_refresh_service


def get_source_management_service(
    request: Request,
) -> SourceManagementService:
    return request.app.state.source_management_service


def get_graph_completion_service(
    request: Request,
) -> GraphCompletionService:
    return request.app.state.graph_completion_service


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_factory(
    request: Request,
) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


ProviderServiceDep = Annotated[ProviderService, Depends(get_provider_service)]
ProviderRouterDep = Annotated[ProviderRouter, Depends(get_provider_router)]
SearchToolServiceDep = Annotated[
    SearchToolService, Depends(get_search_tool_service)
]
BackgroundJobServiceDep = Annotated[
    BackgroundJobService, Depends(get_background_job_service)
]
BriefingQueryServiceDep = Annotated[
    BriefingQueryService, Depends(get_briefing_query_service)
]
CapabilityRegistryDep = Annotated[
    CapabilityRegistry, Depends(get_capability_registry)
]
ToolRegistryDep = Annotated[ToolRegistry, Depends(get_tool_registry)]
AtlasSessionServiceDep = Annotated[
    AtlasSessionService, Depends(get_atlas_session_service)
]
ActiveChatRegistryDep = Annotated[
    ActiveChatRegistry, Depends(get_active_chat_registry)
]
ActiveActionRegistryDep = Annotated[
    ActiveActionRegistry, Depends(get_active_action_registry)
]
DataSourceServiceDep = Annotated[
    DataSourceService, Depends(get_data_source_service)
]
SystemConfigServiceDep = Annotated[
    SystemConfigService, Depends(get_system_config_service)
]
DomainServiceDep = Annotated[
    DomainService, Depends(get_domain_service)
]
DomainNameReviewServiceDep = Annotated[
    DomainNameReviewService,
    Depends(get_domain_name_review_service),
]
KnowledgeCandidateServiceDep = Annotated[
    KnowledgeCandidateService,
    Depends(get_knowledge_candidate_service),
]
ProposalJudgmentServiceDep = Annotated[
    ProposalJudgmentService,
    Depends(get_proposal_judgment_service),
]
GraphServiceDep = Annotated[
    GraphService, Depends(get_graph_service)
]
GraphSearchServiceDep = Annotated[
    GraphSearchService, Depends(get_graph_search_service)
]
GraphEditServiceDep = Annotated[
    GraphEditService, Depends(get_graph_edit_service)
]
CandidateServiceDep = Annotated[
    CandidateService, Depends(get_candidate_service)
]
DomainProvisioningServiceDep = Annotated[
    DomainProvisioningService,
    Depends(get_domain_provisioning_service),
]
RetentionServiceDep = Annotated[
    RetentionService, Depends(get_retention_service)
]
ToolUsageServiceDep = Annotated[
    ToolUsageService, Depends(get_tool_usage_service)
]
ExecutionRunServiceDep = Annotated[
    ExecutionRunService, Depends(get_execution_run_service)
]
EmbeddingServiceDep = Annotated[
    EmbeddingService, Depends(get_embedding_service)
]
DomainRefreshServiceDep = Annotated[
    DomainRefreshService, Depends(get_domain_refresh_service)
]
SourceManagementServiceDep = Annotated[
    SourceManagementService, Depends(get_source_management_service)
]
SourceRejectionServiceDep = Annotated[
    SourceRejectionService,
    Depends(get_source_rejection_service),
]
GraphCompletionServiceDep = Annotated[
    GraphCompletionService,
    Depends(get_graph_completion_service),
]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionFactoryDep = Annotated[
    async_sessionmaker[AsyncSession], Depends(get_session_factory)
]
