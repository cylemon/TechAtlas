from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1 import api_router
from app.capabilities.factory import build_capability_registry
from app.capabilities.registry import ToolRegistry
from app.config import Settings, get_settings
from app.db.session import create_engine, create_session_factory, init_models
from app.errors import AppError
from app.ingestion.scheduler import SourceScheduler
from app.ingestion.service import DataSourceService
from app.proposals.pipeline import ProposalPipeline
from app.providers.router import ProviderRouter
from app.providers.service import ProviderService
from app.providers.vault import KeyringMasterKeyStore, SecretVault
from app.search.service import SearchToolService
from app.services.atlas import (
    ActiveActionRegistry,
    ActiveChatRegistry,
    AtlasSessionService,
)
from app.services.background_jobs import BackgroundJobService
from app.services.briefing_entries import BriefingEntryService
from app.services.briefings import BriefingQueryService
from app.services.candidates import CandidateService
from app.services.configs import SystemConfigService
from app.services.domain_name_review import DomainNameReviewService
from app.services.domain_provisioning import DomainProvisioningService
from app.services.domains import DomainService
from app.services.embeddings import (
    EmbeddingIndexScheduler,
    EmbeddingService,
)
from app.services.execution_runs import (
    ExecutionRunService,
    configure_execution_run_service,
)
from app.services.graph import GraphService
from app.services.graph_edit import GraphEditService
from app.services.graph_search import GraphSearchService
from app.services.knowledge_candidates import (
    KnowledgeCandidateService,
)
from app.services.knowledge_integration import (
    KnowledgeIntegrationWriter,
)
from app.services.proposal_events import ProposalEventNotifier
from app.services.proposal_judgments import (
    ProposalJudgmentService,
)
from app.services.source_rejection_service import (
    SourceRejectionService,
)
from app.services.retention import (
    RetentionScheduler,
    RetentionService,
)
from app.services.tool_usage import ToolUsageService
from app.workflows.briefing import BriefingScheduler
from app.workflows.domain_enrichment import (
    DomainEnrichmentScheduler,
    DomainEnrichmentService,
)
from app.workflows.domain_judgment import DomainJudgeService
from app.workflows.domain_profile import (
    DomainProfileScheduler,
    DomainProfileService,
)
from app.workflows.domain_refresh import (
    DomainRefreshScheduler,
    DomainRefreshService,
)
from app.workflows.extraction import ExtractionService
from app.workflows.extraction_scheduler import ExtractionScheduler
from app.workflows.graph_completion import (
    GraphCompletionScheduler,
    GraphCompletionService,
    RelationReviewSweepScheduler,
)
from app.workflows.knowledge_integration import (
    KnowledgeIntegrationPlanner,
    KnowledgeIntegrationRunner,
    KnowledgeIntegrationScheduler,
)
from app.workflows.knowledge_judgment import (
    KnowledgeJudgeService,
)
from app.workflows.orphan_resolver import OrphanResolverService
from app.workflows.proposal_judgment import (
    ProposalJudgmentRunner,
    ProposalJudgmentScheduler,
)
from app.workflows.relation_review import RelationReviewService
from app.workflows.scout import ScoutService
from app.workflows.source_management import (
    SourceManagementScheduler,
    SourceManagementService,
)
from app.workflows.web_verification import WebVerificationService

logger = logging.getLogger("techatlas")


def create_app(
    settings: Settings | None = None,
    vault: SecretVault | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_engine(settings.db_path)
        session_factory = create_session_factory(engine)
        await init_models(engine)
        execution_run_service = ExecutionRunService(session_factory)
        await execution_run_service.recover_interrupted()
        configure_execution_run_service(execution_run_service)
        execution_run_service.start_worker()
        system_config_service = SystemConfigService(session_factory)
        await system_config_service.startup()
        active_vault = app.state.vault or SecretVault(
            KeyringMasterKeyStore(
                settings.keyring_service,
                settings.keyring_username,
            )
        )
        service = ProviderService(
            session_factory=session_factory,
            vault=active_vault,
            settings=settings,
        )
        search_tool_service = SearchToolService(
            session_factory=session_factory,
            vault=active_vault,
            settings=settings,
        )
        provider_router = ProviderRouter(service)
        service.set_config_listener(provider_router.invalidate)
        embedding_service = EmbeddingService(
            session_factory,
            provider_router,
            settings,
        )
        embedding_scheduler = EmbeddingIndexScheduler(
            embedding_service,
            settings.embedding_index_interval_sec,
        )
        embedding_service.set_wake_listener(embedding_scheduler.wake)
        briefing_entry_service = BriefingEntryService(
            session_factory,
            provider_router,
            settings,
        )
        atlas_session_service = AtlasSessionService(session_factory)
        proposal_event_notifier = ProposalEventNotifier(
            session_factory, atlas_session_service
        )

        async def _on_job_finished(job_id: str) -> None:
            await briefing_entry_service.record_job_finished(job_id)
            await proposal_event_notifier.notify_job_finished(job_id)

        background_job_service = BackgroundJobService(
            session_factory,
            on_job_finished=_on_job_finished,
        )
        tool_usage_service = ToolUsageService(session_factory)
        await background_job_service.recover_interrupted()
        domain_profile_service = DomainProfileService(
            session_factory,
            provider_router,
            settings,
            background_job_service,
        )
        domain_profile_scheduler = DomainProfileScheduler(
            domain_profile_service,
            settings.background_job_interval_sec,
        )
        await domain_profile_service.backfill_missing()
        source_management_service = SourceManagementService(
            session_factory,
            background_job_service,
            system_config_service,
            provider_router=provider_router,
            settings=settings,
            search_tools=search_tool_service,
        )
        source_rejection_service = SourceRejectionService(
            session_factory,
            domain_enqueuer=(
                source_management_service.enqueue_domain_discovery
            ),
            candidate_enqueuer=(
                source_management_service.enqueue_candidate_discovery
            ),
        )
        proposal_judgment_service = ProposalJudgmentService(
            session_factory
        )
        orphan_resolver = OrphanResolverService(
            session_factory,
            provider_router,
            settings,
        )
        relation_review_service = RelationReviewService(
            session_factory,
            provider_router,
            settings,
        )
        graph_completion_service = GraphCompletionService(
            session_factory,
            background_job_service,
            orphan_resolver,
            relation_review_service,
            settings,
        )
        graph_completion_scheduler = GraphCompletionScheduler(
            graph_completion_service,
            settings.background_job_interval_sec,
        )
        knowledge_integration_planner = KnowledgeIntegrationPlanner(
            session_factory,
            provider_router,
            settings,
            orphan_resolver=orphan_resolver,
            relation_review=relation_review_service,
        )
        knowledge_integration_runner = KnowledgeIntegrationRunner(
            session_factory,
            knowledge_integration_planner,
            background_job_service,
            settings,
        )
        knowledge_integration_scheduler = (
            KnowledgeIntegrationScheduler(
                knowledge_integration_runner,
                settings.background_job_interval_sec,
            )
        )
        knowledge_integration_writer = KnowledgeIntegrationWriter(
            session_factory,
            relation_review=relation_review_service,
            bridge_enqueuer=graph_completion_service.enqueue_bridge,
            relink_enqueuer=graph_completion_service.enqueue_relink,
        )
        knowledge_candidate_service = KnowledgeCandidateService(
            session_factory,
            writer=knowledge_integration_writer,
            integration_enqueuer=(
                knowledge_integration_runner.enqueue_item
            ),
        )
        candidate_service = CandidateService(
            session_factory,
            judgment_enqueuer=(
                proposal_judgment_service.enqueue_rejudge
            ),
            source_discovery_enqueuer=(
                source_management_service.enqueue_candidate_discovery
            ),
            provider_router=provider_router,
            settings=settings,
        )
        domain_provisioning_service = DomainProvisioningService(
            session_factory,
            candidate_service,
            source_discovery_enqueuer=(
                source_management_service.enqueue_domain_discovery
            ),
        )
        web_verification_service = WebVerificationService(
            search_tool_service, settings
        )
        domain_judge_service = DomainJudgeService(
            session_factory,
            provider_router,
            settings,
        )
        knowledge_judge_service = KnowledgeJudgeService(
            session_factory,
            provider_router,
            settings,
        )
        proposal_pipeline = ProposalPipeline(
            session_factory,
            settings,
            judgment_service=proposal_judgment_service,
            web_verification=web_verification_service,
            domain_judge=domain_judge_service,
            knowledge_judge=knowledge_judge_service,
            source_discovery_enqueuer=(
                source_management_service.enqueue_candidate_discovery
            ),
            integration_enqueuer=(
                knowledge_integration_runner.enqueue_items
            ),
        )
        proposal_judgment_runner = ProposalJudgmentRunner(
            proposal_pipeline, background_job_service
        )
        proposal_judgment_scheduler = ProposalJudgmentScheduler(
            proposal_judgment_runner,
            settings.background_job_interval_sec,
        )
        source_management_scheduler = SourceManagementScheduler(
            source_management_service,
            settings.background_job_interval_sec,
        )
        scout_service = ScoutService(
            session_factory,
            provider_router,
            settings,
            judgment_enqueuer=(
                proposal_judgment_service.enqueue_scout_proposal
            ),
        )
        graph_edit_service = GraphEditService(
            session_factory,
            relink_enqueuer=graph_completion_service.enqueue_relink,
        )
        relation_review_sweep_scheduler = RelationReviewSweepScheduler(
            graph_completion_service,
            settings.relation_review_sweep_interval_sec,
        )
        await graph_completion_service.repair_no_anchor_jobs()
        extraction_service = ExtractionService(
            session_factory,
            provider_router,
            settings,
            scout_service=scout_service,
            relink_enqueuer=graph_completion_service.enqueue_relink,
            knowledge_judge=knowledge_judge_service,
            integration_enqueuer=(
                knowledge_integration_runner.enqueue_items
            ),
        )
        capability_registry = build_capability_registry(
            candidate_service, proposal_pipeline
        )
        tool_registry = ToolRegistry(
            capability_registry,
            usage_recorder=tool_usage_service.record,
        )
        domain_enrichment_service = DomainEnrichmentService(
            session_factory,
            provider_router,
            settings,
            background_jobs=background_job_service,
            relink_enqueuer=graph_completion_service.enqueue_relink,
        )
        domain_enrichment_scheduler = DomainEnrichmentScheduler(
            domain_enrichment_service,
            settings.background_job_interval_sec,
        )
        briefing_query_service = BriefingQueryService(
            session_factory, settings
        )
        briefing_scheduler = BriefingScheduler(
            briefing_entry_service,
            settings.briefing_scheduler_interval_sec,
            settings.briefing_reconcile_interval_sec,
        )
        active_chat_registry = ActiveChatRegistry()
        active_action_registry = ActiveActionRegistry()
        domain_service = DomainService(session_factory)
        domain_name_review_service = DomainNameReviewService(
            session_factory, provider_router, settings
        )
        graph_service = GraphService(session_factory)
        graph_search_service = GraphSearchService(
            session_factory,
            provider_router,
            settings,
        )
        retention_service = RetentionService(
            session_factory, settings
        )
        retention_scheduler = RetentionScheduler(
            retention_service,
            settings.retention_cleanup_interval_sec,
        )
        data_source_service = DataSourceService(
            session_factory=session_factory,
            settings=settings,
        )
        await data_source_service.recover_interrupted_jobs()
        source_scheduler = SourceScheduler(
            data_source_service,
            settings.source_scheduler_interval_sec,
        )
        extraction_scheduler = ExtractionScheduler(
            extraction_service,
            settings.extraction_scheduler_interval_sec,
        )
        domain_refresh_service = DomainRefreshService(
            session_factory,
            settings,
            background_jobs=background_job_service,
            data_sources=data_source_service,
            extraction=extraction_service,
        )
        domain_refresh_scheduler = DomainRefreshScheduler(
            domain_refresh_service,
            settings.background_job_interval_sec,
        )
        await service.startup()
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.vault = active_vault
        app.state.provider_service = service
        app.state.provider_router = provider_router
        app.state.search_tool_service = search_tool_service
        app.state.capability_registry = capability_registry
        app.state.tool_registry = tool_registry
        app.state.atlas_session_service = atlas_session_service
        app.state.proposal_event_notifier = proposal_event_notifier
        app.state.active_chat_registry = active_chat_registry
        app.state.active_action_registry = active_action_registry
        app.state.domain_service = domain_service
        app.state.domain_name_review_service = (
            domain_name_review_service
        )
        app.state.knowledge_candidate_service = (
            knowledge_candidate_service
        )
        app.state.knowledge_integration_runner = (
            knowledge_integration_runner
        )
        app.state.knowledge_integration_scheduler = (
            knowledge_integration_scheduler
        )
        app.state.candidate_service = candidate_service
        app.state.domain_provisioning_service = (
            domain_provisioning_service
        )
        app.state.proposal_judgment_service = (
            proposal_judgment_service
        )
        app.state.proposal_judgment_runner = (
            proposal_judgment_runner
        )
        app.state.proposal_pipeline = proposal_pipeline
        app.state.source_management_service = source_management_service
        app.state.source_rejection_service = source_rejection_service
        app.state.graph_service = graph_service
        app.state.graph_edit_service = graph_edit_service
        app.state.graph_search_service = graph_search_service
        app.state.retention_service = retention_service
        app.state.retention_scheduler = retention_scheduler
        app.state.embedding_service = embedding_service
        app.state.embedding_scheduler = embedding_scheduler
        app.state.data_source_service = data_source_service
        app.state.source_scheduler = source_scheduler
        app.state.extraction_service = extraction_service
        app.state.extraction_scheduler = extraction_scheduler
        app.state.background_job_service = background_job_service
        app.state.execution_run_service = execution_run_service
        app.state.tool_usage_service = tool_usage_service
        app.state.domain_profile_service = domain_profile_service
        app.state.domain_profile_scheduler = (
            domain_profile_scheduler
        )
        app.state.proposal_judgment_scheduler = (
            proposal_judgment_scheduler
        )
        app.state.source_management_scheduler = (
            source_management_scheduler
        )
        app.state.domain_enrichment_service = (
            domain_enrichment_service
        )
        app.state.domain_enrichment_scheduler = (
            domain_enrichment_scheduler
        )
        app.state.relation_review_service = (
            relation_review_service
        )
        app.state.graph_completion_service = (
            graph_completion_service
        )
        app.state.graph_completion_scheduler = (
            graph_completion_scheduler
        )
        app.state.relation_review_sweep_scheduler = (
            relation_review_sweep_scheduler
        )
        app.state.domain_refresh_service = domain_refresh_service
        app.state.domain_refresh_scheduler = (
            domain_refresh_scheduler
        )
        app.state.briefing_query_service = briefing_query_service
        app.state.briefing_entry_service = briefing_entry_service
        app.state.briefing_scheduler = briefing_scheduler
        app.state.system_config_service = system_config_service
        source_scheduler.start()
        extraction_scheduler.start()
        domain_profile_scheduler.start()
        proposal_judgment_scheduler.start()
        knowledge_integration_scheduler.start()
        source_management_scheduler.start()
        domain_enrichment_scheduler.start()
        graph_completion_scheduler.start()
        if settings.relation_review_sweep_enabled:
            relation_review_sweep_scheduler.start()
        domain_refresh_scheduler.start()
        briefing_scheduler.start()
        retention_scheduler.start()
        embedding_scheduler.start()
        try:
            yield
        finally:
            await embedding_scheduler.stop()
            await retention_scheduler.stop()
            await briefing_scheduler.stop()
            await domain_profile_scheduler.stop()
            await proposal_judgment_scheduler.stop()
            await knowledge_integration_scheduler.stop()
            await source_management_scheduler.stop()
            await domain_enrichment_scheduler.stop()
            await relation_review_sweep_scheduler.stop()
            await graph_completion_scheduler.stop()
            await domain_refresh_scheduler.stop()
            await extraction_scheduler.stop()
            await source_scheduler.stop()
            await data_source_service.shutdown()
            await execution_run_service.stop_worker()
            configure_execution_run_service(None)
            await provider_router.aclose_all()
            await engine.dispose()

    app = FastAPI(
        title="TechAtlas API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.vault = vault

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AppError)
    async def _app_error_handler(_request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.code,
                "message": exc.message,
                "data": exc.data,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(
        _request: Request, _exc: RequestValidationError
    ):
        # Do not echo validation inputs: a malformed API-key payload must not
        # be reflected back in the response.
        return JSONResponse(
            status_code=422,
            content={
                "code": 42200,
                "message": "请求参数校验失败。",
                "data": None,
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled_error_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled API error", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={
                "code": 50000,
                "message": "服务内部错误。",
                "data": None,
            },
        )

    app.include_router(api_router, prefix=settings.api_prefix)

    @app.get("/api/health")
    async def health():
        return {"code": 0, "message": "ok", "data": {"status": "ok"}}

    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend_dist.exists():
        app.mount(
            "/",
            StaticFiles(directory=frontend_dist, html=True),
            name="frontend",
        )

    return app


app = create_app()
