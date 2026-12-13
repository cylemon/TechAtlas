from __future__ import annotations

from pydantic import BaseModel, Field

from app.capabilities.base import (
    Capability,
    CapabilityContext,
    CapabilitySpec,
)
from app.ingestion.service import DataSourceService
from app.services.execution_runs import track_execution_unit
from app.services.proposal_judgments import (
    ProposalJudgmentService,
)
from app.workflows.extraction import ExtractionService
from app.workflows.orphan_resolver import OrphanResolverService
from app.workflows.scout import ScoutService


class WebSearchInput(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    max_results: int = Field(5, ge=1, le=10)


class WebSearchCapability(Capability):
    spec = CapabilitySpec(
        name="web_search",
        description=(
            "检索外部权威网页/论文以核验技术事实。仅在用户明确要求核验"
            "外部事实或提供链接/论文时调用。未配置检索服务时返回 "
            "degraded=True，不得据此编造结论。"
        ),
        input_model=WebSearchInput,
        triggers=frozenset({"AGENT"}),
        effect="READ",
        timeout_sec=30,
    )

    async def run(self, ctx: CapabilityContext, payload: WebSearchInput) -> dict:
        if ctx.search_service is None:
            return {
                "provider": "none",
                "items": [],
                "degraded": True,
                "error_message": "外部检索服务尚未配置，当前无法联网核验。",
            }
        return await ctx.search_service.search(
            query=payload.query,
            max_results=payload.max_results,
        )


class RunExtractionInput(BaseModel):
    limit: int | None = Field(None, ge=1, le=100)


class RunExtractionCapability(Capability):
    spec = CapabilitySpec(
        name="run_extraction",
        description=(
            "消费 source_domain_processing 的待处理行，执行领域相关性过滤、"
            "混合本体抽取与证据门控判断，结果写入候选知识/候选领域。"
            "仅由调度器/事件触发，不暴露给模型。"
        ),
        input_model=RunExtractionInput,
        triggers=frozenset({"SCHEDULER", "EVENT"}),
        effect="WRITE_AUTO",
        execution="ASYNC",
        timeout_sec=900,
    )

    async def run(
        self, ctx: CapabilityContext, payload: RunExtractionInput
    ) -> dict:
        judgments = ProposalJudgmentService(ctx.session_factory)
        scout = ScoutService(
            ctx.session_factory,
            ctx.provider_router,
            ctx.settings,
            judgment_enqueuer=judgments.enqueue_scout_proposal,
        )
        service = ExtractionService(
            ctx.session_factory,
            ctx.provider_router,
            ctx.settings,
            scout_service=scout,
        )
        return await service.run_pending(payload.limit)


class ResolveOrphansInput(BaseModel):
    domain_id: str = Field(min_length=1)
    entity_ids: list[str] = Field(min_length=1, max_length=50)


class ResolveOrphansCapability(Capability):
    spec = CapabilitySpec(
        name="resolve_orphans",
        description=(
            "为指定领域中新入库的孤岛节点推理最多 2 跳的 AI_INFERRED "
            "桥梁路径；无法形成合理解释时保持孤岛。仅由事件/调度器触发，"
            "不暴露给模型，不生成 evidence_links。"
        ),
        input_model=ResolveOrphansInput,
        triggers=frozenset({"EVENT", "SCHEDULER"}),
        effect="WRITE_AUTO",
        execution="ASYNC",
        timeout_sec=300,
    )

    async def run(
        self, ctx: CapabilityContext, payload: ResolveOrphansInput
    ) -> dict:
        service = OrphanResolverService(
            ctx.session_factory,
            ctx.provider_router,
            ctx.settings,
        )
        async with track_execution_unit(
            "graph_completion",
            trigger_source="EVENT",
            run_ref_type="DOMAIN",
            run_ref_id=payload.domain_id,
        ) as run:
            result = await service.resolve_for_entities(
                domain_id=payload.domain_id,
                entity_ids=payload.entity_ids,
                selection=ctx.selection,
            )
            if result.get("failed"):
                run.mark_degraded("部分孤岛补全失败。")
            return result


class FetchDueSourcesInput(BaseModel):
    pass


class FetchDueSourcesCapability(Capability):
    spec = CapabilitySpec(
        name="fetch_due_sources",
        description=(
            "扫描到期的启用信源，创建并执行抓取任务；落 sources 证据并"
            "为绑定领域补齐处理账本。仅由调度器触发，不暴露给模型。"
        ),
        input_model=FetchDueSourcesInput,
        triggers=frozenset({"SCHEDULER"}),
        effect="WRITE_AUTO",
        execution="ASYNC",
        timeout_sec=300,
    )

    async def run(
        self, ctx: CapabilityContext, payload: FetchDueSourcesInput
    ) -> dict:
        service = DataSourceService(
            session_factory=ctx.session_factory,
            settings=ctx.settings,
        )
        return await service.run_due_sources()
