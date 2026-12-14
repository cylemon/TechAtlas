import type {
  AtlasAction,
  AtlasActionDecision,
  AtlasChatRequest,
  AtlasPendingActionsResponse,
  AtlasSessionDetail,
  AtlasSessionsResponse,
  AtlasStreamEvent,
  BackgroundJob,
  Briefing,
  BriefingDeleteResponse,
  BriefingEntriesResponse,
  BriefingsResponse,
  CandidateCardPromoteInput,
  CandidateDeleteResult,
  CandidateOrigin,
  CandidatePatchInput,
  CandidateRejudgeResult,
  CandidateStatus,
  ContentChangesResponse,
  DataSource,
  DataSourceCreateInput,
  DataSourceJob,
  DataSourceUpdateInput,
  DataSourcesResponse,
  DeleteDataSourceResult,
  DeleteDomainResult,
  DomainCandidate,
  DomainNameReview,
  DomainRefreshJob,
  DomainsResponse,
  DomainUpdateInput,
  CurrentBriefingResponse,
  EmbeddingSelectionInput,
  EmbeddingStatus,
  EntityDetail,
  EvolutionOverview,
  ExecutionRunListResponse,
  ExecutionUsageResponse,
  GovernanceConfig,
  GraphEditResult,
  GraphEntityPatchInput,
  GraphNodePosition,
  GraphPositionsResponse,
  GraphRelationPatchInput,
  GraphRelinkJob,
  GraphResponse,
  GraphSearchResponse,
  GraphStatus,
  IngestionStatusResponse,
  KnowledgeAcceptResult,
  KnowledgeCandidate,
  KnowledgeCandidateList,
  KnowledgeCandidatePatchInput,
  KnowledgeDecisionInput,
  KnowledgeIntegrationRetryResult,
  KnowledgeRejectResult,
  LatestBriefingResponse,
  RelationDetail,
  SeedDomain,
  ModelDelta,
  ProvidersSnapshot,
  RemoteModelsResponse,
  SearchToolCreateInput,
  SearchToolsResponse,
  SearchToolTestResponse,
  SearchToolUpdateInput,
  SourceBindingEventList,
  SourceCoverage,
  SourceEventUndoResult,
  SourceFavoriteResult,
  SourceRejectionList,
  SourceRejectionResult,
  SourceReviewResult,
  TestProviderResponse,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api/v1";

interface Envelope<T> {
  code: number;
  message: string;
  data: T;
}

export class ApiError extends Error {
  status: number;
  code: number;
  data: unknown;

  constructor(
    message: string,
    status: number,
    code: number,
    data: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  let body: Envelope<T> | null = null;
  try {
    body = (await response.json()) as Envelope<T>;
  } catch {
    body = null;
  }

  if (!response.ok) {
    throw new ApiError(
      body?.message ?? `请求失败（HTTP ${response.status}）`,
      response.status,
      body?.code ?? response.status,
      body?.data ?? null,
    );
  }

  if (!body) {
    throw new ApiError("服务返回了空响应。", response.status, 50000);
  }

  return body.data;
}

export const api = {
  getProviders(): Promise<ProvidersSnapshot> {
    return request<ProvidersSnapshot>("/providers");
  },

  updateProvider(
    providerId: string,
    patch: { endpoint?: string; models?: ModelDelta[] },
  ): Promise<ProvidersSnapshot> {
    return request<ProvidersSnapshot>(`/providers/${providerId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  saveKey(
    providerId: string,
    apiKey: string,
  ): Promise<TestProviderResponse> {
    return request<TestProviderResponse>(`/providers/${providerId}/key`, {
      method: "PUT",
      body: JSON.stringify({ api_key: apiKey }),
    });
  },

  removeKey(providerId: string): Promise<ProvidersSnapshot> {
    return request<ProvidersSnapshot>(`/providers/${providerId}/key`, {
      method: "DELETE",
    });
  },

  testProvider(
    providerId: string,
    payload: { api_key?: string; endpoint?: string } = {},
  ): Promise<TestProviderResponse> {
    return request<TestProviderResponse>(`/providers/${providerId}/test`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getRemoteModels(providerId: string): Promise<RemoteModelsResponse> {
    return request<RemoteModelsResponse>(
      `/providers/${providerId}/remote-models`,
    );
  },

  setStartupDefault(
    providerId: string,
    modelId: string,
  ): Promise<ProvidersSnapshot> {
    return request<ProvidersSnapshot>("/providers/startup-default", {
      method: "PUT",
      body: JSON.stringify({
        provider_id: providerId,
        model_id: modelId,
      }),
    });
  },

  getEmbeddingStatus(): Promise<EmbeddingStatus> {
    return request<EmbeddingStatus>("/embedding");
  },

  saveEmbeddingSelection(
    payload: EmbeddingSelectionInput,
  ): Promise<EmbeddingStatus> {
    return request<EmbeddingStatus>("/embedding", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  clearEmbeddingSelection(): Promise<EmbeddingStatus> {
    return request<EmbeddingStatus>("/embedding", {
      method: "DELETE",
    });
  },

  listSearchTools(): Promise<SearchToolsResponse> {
    return request<SearchToolsResponse>("/search-tools");
  },

  createSearchTool(
    payload: SearchToolCreateInput,
  ): Promise<SearchToolsResponse> {
    return request<SearchToolsResponse>("/search-tools", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateSearchTool(
    toolId: string,
    patch: SearchToolUpdateInput,
  ): Promise<SearchToolsResponse> {
    return request<SearchToolsResponse>(
      `/search-tools/${encodeURIComponent(toolId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    );
  },

  deleteSearchTool(toolId: string): Promise<SearchToolsResponse> {
    return request<SearchToolsResponse>(
      `/search-tools/${encodeURIComponent(toolId)}`,
      { method: "DELETE" },
    );
  },

  testSearchTool(toolId: string): Promise<SearchToolTestResponse> {
    return request<SearchToolTestResponse>(
      `/search-tools/${encodeURIComponent(toolId)}/test`,
      { method: "POST" },
    );
  },

  listDataSources(): Promise<DataSourcesResponse> {
    return request<DataSourcesResponse>("/data-sources");
  },

  createDataSource(
    payload: DataSourceCreateInput,
  ): Promise<DataSource> {
    return request<DataSource>("/data-sources", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateDataSource(
    sourceId: string,
    patch: DataSourceUpdateInput,
  ): Promise<DataSource> {
    return request<DataSource>(
      `/data-sources/${encodeURIComponent(sourceId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    );
  },

  deleteDataSource(
    sourceId: string,
  ): Promise<DeleteDataSourceResult> {
    return request<DeleteDataSourceResult>(
      `/data-sources/${encodeURIComponent(sourceId)}`,
      { method: "DELETE" },
    );
  },

  getDataSourceJob(jobId: string): Promise<DataSourceJob> {
    return request<DataSourceJob>(
      `/data-sources/jobs/${encodeURIComponent(jobId)}`,
    );
  },

  listDataSourceEvents(
    sourceId: string,
    domainId?: string,
  ): Promise<SourceBindingEventList> {
    const search = new URLSearchParams();
    if (domainId) search.set("domain_id", domainId);
    search.set("limit", "50");
    return request<SourceBindingEventList>(
      `/data-sources/${encodeURIComponent(sourceId)}/binding-events?${search.toString()}`,
    );
  },

  listDomains(): Promise<DomainsResponse> {
    return request<DomainsResponse>("/domains");
  },

  updateDomain(
    domainId: string,
    patch: DomainUpdateInput,
  ): Promise<SeedDomain> {
    return request<SeedDomain>(
      `/domains/${encodeURIComponent(domainId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    );
  },

  getDomainSourceCoverage(
    domainId: string,
  ): Promise<SourceCoverage> {
    return request<SourceCoverage>(
      `/domains/${encodeURIComponent(domainId)}/source-coverage`,
    );
  },

  refreshDomain(domainId: string): Promise<DomainRefreshJob> {
    return request<DomainRefreshJob>(
      `/domains/${encodeURIComponent(domainId)}/refresh`,
      { method: "POST" },
    );
  },

  reviewDomainName(
    domainId: string,
    name: string,
  ): Promise<DomainNameReview> {
    return request<DomainNameReview>(
      `/domains/${encodeURIComponent(domainId)}/name-review`,
      {
        method: "POST",
        body: JSON.stringify({ name }),
      },
    );
  },

  reviewDomainSources(
    domainId: string,
  ): Promise<SourceReviewResult> {
    return request<SourceReviewResult>(
      `/domains/${encodeURIComponent(domainId)}/source-review`,
      { method: "POST" },
    );
  },

  listDomainSourceRejections(
    domainId: string,
  ): Promise<SourceRejectionList> {
    return request<SourceRejectionList>(
      `/domains/${encodeURIComponent(domainId)}/source-rejections`,
    );
  },

  restoreDomainSourceRejection(
    domainId: string,
    rejectionId: string,
  ): Promise<SourceRejectionResult> {
    return request<SourceRejectionResult>(
      `/domains/${encodeURIComponent(domainId)}/source-rejections/${encodeURIComponent(rejectionId)}/restore`,
      { method: "POST" },
    );
  },

  reevaluateDomainSourceRejection(
    domainId: string,
    rejectionId: string,
  ): Promise<SourceRejectionResult> {
    return request<SourceRejectionResult>(
      `/domains/${encodeURIComponent(domainId)}/source-rejections/${encodeURIComponent(rejectionId)}/re-evaluate`,
      { method: "POST" },
    );
  },

  listCandidateSourceRejections(
    candidateId: string,
  ): Promise<SourceRejectionList> {
    return request<SourceRejectionList>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}/source-rejections`,
    );
  },

  restoreCandidateSourceRejection(
    candidateId: string,
    rejectionId: string,
  ): Promise<SourceRejectionResult> {
    return request<SourceRejectionResult>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}/source-rejections/${encodeURIComponent(rejectionId)}/restore`,
      { method: "POST" },
    );
  },

  reevaluateCandidateSourceRejection(
    candidateId: string,
    rejectionId: string,
  ): Promise<SourceRejectionResult> {
    return request<SourceRejectionResult>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}/source-rejections/${encodeURIComponent(rejectionId)}/re-evaluate`,
      { method: "POST" },
    );
  },

  listDomainSourceEvents(
    domainId: string,
  ): Promise<SourceBindingEventList> {
    return request<SourceBindingEventList>(
      `/domains/${encodeURIComponent(domainId)}/source-events?limit=50`,
    );
  },

  undoDomainSourceEvent(
    domainId: string,
    eventId: string,
  ): Promise<SourceEventUndoResult> {
    return request<SourceEventUndoResult>(
      `/domains/${encodeURIComponent(domainId)}/source-events/${encodeURIComponent(eventId)}/undo`,
      { method: "POST" },
    );
  },

  deleteDomain(domainId: string): Promise<DeleteDomainResult> {
    return request<DeleteDomainResult>(
      `/domains/${encodeURIComponent(domainId)}`,
      { method: "DELETE" },
    );
  },

  listCandidates(
    params: {
      status?: CandidateStatus | "ALL";
      origin?: CandidateOrigin | "ALL";
    } = {},
  ): Promise<EvolutionOverview> {
    const search = new URLSearchParams();
    if (params.status) {
      search.set("status", params.status);
    }
    if (params.origin) {
      search.set("origin", params.origin);
    }
    const query = search.toString();
    return request<EvolutionOverview>(
      `/evolution/overview${query ? `?${query}` : ""}`,
    );
  },

  getCandidate(candidateId: string): Promise<DomainCandidate> {
    return request<DomainCandidate>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}`,
    );
  },

  patchCandidate(
    candidateId: string,
    payload: CandidatePatchInput,
  ): Promise<DomainCandidate> {
    return request<DomainCandidate>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  rejudgeCandidate(
    candidateId: string,
  ): Promise<CandidateRejudgeResult> {
    return request<CandidateRejudgeResult>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}/rejudge`,
      { method: "POST" },
    );
  },

  reviewCandidateSources(
    candidateId: string,
  ): Promise<SourceReviewResult> {
    return request<SourceReviewResult>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}/source-review`,
      { method: "POST" },
    );
  },

  promoteCandidateCard(
    candidateId: string,
    payload: CandidateCardPromoteInput,
  ): Promise<DomainCandidate> {
    return request<DomainCandidate>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}/promote`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  deleteCandidate(candidateId: string): Promise<CandidateDeleteResult> {
    return request<CandidateDeleteResult>(
      `/evolution/candidates/${encodeURIComponent(candidateId)}`,
      { method: "DELETE" },
    );
  },

  listKnowledgeCandidates(
    params: {
      domainId?: string | null;
      status?:
        | "PENDING_CONFIRMATION"
        | "INTEGRATION_FAILED"
        | "ALL";
    } = {},
  ): Promise<KnowledgeCandidateList> {
    const search = new URLSearchParams();
    if (params.domainId) search.set("domain_id", params.domainId);
    if (params.status) search.set("status", params.status);
    const query = search.toString();
    return request<KnowledgeCandidateList>(
      query
        ? `/knowledge-candidates?${query}`
        : "/knowledge-candidates",
    );
  },

  getKnowledgeCandidate(
    itemType: "ENTITY" | "RELATION",
    itemId: string,
  ): Promise<KnowledgeCandidate> {
    return request<KnowledgeCandidate>(
      `/knowledge-candidates/${itemType}/${encodeURIComponent(itemId)}`,
    );
  },

  patchKnowledgeCandidate(
    itemType: "ENTITY" | "RELATION",
    itemId: string,
    payload: KnowledgeCandidatePatchInput,
  ): Promise<KnowledgeCandidate> {
    return request<KnowledgeCandidate>(
      `/knowledge-candidates/${itemType}/${encodeURIComponent(itemId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  retryKnowledgeIntegration(
    itemType: "ENTITY" | "RELATION",
    itemId: string,
  ): Promise<KnowledgeIntegrationRetryResult> {
    return request<KnowledgeIntegrationRetryResult>(
      `/knowledge-candidates/${itemType}/${encodeURIComponent(itemId)}/integration/retry`,
      { method: "POST" },
    );
  },

  setKnowledgeOrphanOnly(
    itemType: "ENTITY" | "RELATION",
    itemId: string,
  ): Promise<KnowledgeCandidate> {
    return request<KnowledgeCandidate>(
      `/knowledge-candidates/${itemType}/${encodeURIComponent(itemId)}/integration/orphan-only`,
      { method: "POST" },
    );
  },

  acceptKnowledgeCandidates(
    domainId: string,
    payload: KnowledgeDecisionInput,
  ): Promise<KnowledgeAcceptResult> {
    return request<KnowledgeAcceptResult>(
      `/domains/${encodeURIComponent(domainId)}/knowledge-candidates/accept`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  rejectKnowledgeCandidates(
    domainId: string,
    payload: KnowledgeDecisionInput,
  ): Promise<KnowledgeRejectResult> {
    return request<KnowledgeRejectResult>(
      `/domains/${encodeURIComponent(domainId)}/knowledge-candidates/reject`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  getGraph(params: {
    domainId?: string | null;
    includeInferred?: boolean;
    includeSuperseded?: boolean;
    status?: GraphStatus;
    entityType?: string;
    relationType?: string;
    evidenceSourceId?: string;
  } = {}): Promise<GraphResponse> {
    const search = new URLSearchParams();
    if (params.domainId) search.set("domain_id", params.domainId);
    if (params.includeInferred === false) {
      search.set("include_inferred", "false");
    }
    if (params.includeSuperseded) {
      search.set("include_superseded", "true");
    }
    if (params.status && params.status !== "VERIFIED") {
      search.set("status", params.status);
    }
    if (params.entityType) search.set("entity_type", params.entityType);
    if (params.relationType) {
      search.set("relation_type", params.relationType);
    }
    if (params.evidenceSourceId) {
      search.set("evidence_source_id", params.evidenceSourceId);
    }
    const query = search.toString();
    return request<GraphResponse>(
      query ? `/graph?${query}` : "/graph",
    );
  },

  getGraphPositions(
    domainId: string,
  ): Promise<GraphPositionsResponse> {
    return request<GraphPositionsResponse>(
      `/graph/positions?domain_id=${encodeURIComponent(domainId)}`,
    );
  },

  saveGraphPositions(
    domainId: string,
    positions: Record<string, GraphNodePosition>,
  ): Promise<GraphPositionsResponse> {
    return request<GraphPositionsResponse>("/graph/positions", {
      method: "PUT",
      body: JSON.stringify({
        domain_id: domainId,
        positions,
      }),
    });
  },

  relinkGraph(
    domainId: string,
    entityIds: string[] = [],
  ): Promise<GraphRelinkJob> {
    return request<GraphRelinkJob>("/graph/relink", {
      method: "POST",
      body: JSON.stringify({
        domain_id: domainId,
        entity_ids: entityIds,
      }),
    });
  },

  searchGraph(params: {
    query: string;
    domainId?: string | null;
    topK?: number;
  }): Promise<GraphSearchResponse> {
    const search = new URLSearchParams({
      q: params.query,
      top_k: String(params.topK ?? 8),
    });
    if (params.domainId) search.set("domain_id", params.domainId);
    return request<GraphSearchResponse>(
      `/graph/search?${search.toString()}`,
    );
  },

  getEntityDetail(entityId: string): Promise<EntityDetail> {
    return request<EntityDetail>(
      `/entities/${encodeURIComponent(entityId)}/detail`,
    );
  },

  updateEntity(
    entityId: string,
    patch: GraphEntityPatchInput,
  ): Promise<GraphEditResult> {
    return request<GraphEditResult>(
      `/entities/${encodeURIComponent(entityId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    );
  },

  getRelationDetail(relationId: string): Promise<RelationDetail> {
    return request<RelationDetail>(
      `/relations/${encodeURIComponent(relationId)}/detail`,
    );
  },

  updateRelation(
    relationId: string,
    patch: GraphRelationPatchInput,
  ): Promise<GraphEditResult> {
    return request<GraphEditResult>(
      `/relations/${encodeURIComponent(relationId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    );
  },

  setSourceFavorite(
    sourceId: string,
    saved: boolean,
  ): Promise<SourceFavoriteResult> {
    return request<SourceFavoriteResult>(
      `/sources/${encodeURIComponent(sourceId)}/favorite`,
      {
        method: "PATCH",
        body: JSON.stringify({ saved }),
      },
    );
  },

  getExecutionUsage(days = 30): Promise<ExecutionUsageResponse> {
    return request<ExecutionUsageResponse>(
      `/ops/execution-usage?days=${encodeURIComponent(String(days))}`,
    );
  },

  getExecutionRuns(params: {
    unitKey: string;
    days?: number;
    status?: string;
    limit?: number;
  }): Promise<ExecutionRunListResponse> {
    const search = new URLSearchParams();
    search.set("unit_key", params.unitKey);
    search.set("days", String(params.days ?? 30));
    search.set("status", params.status ?? "FAILED,DEGRADED");
    search.set("limit", String(params.limit ?? 20));
    return request<ExecutionRunListResponse>(
      `/ops/execution-runs?${search.toString()}`,
    );
  },

  getIngestionStatus(params: {
    domainId?: string | null;
    limit?: number;
    problemsOnly?: boolean;
  } = {}): Promise<IngestionStatusResponse> {
    const search = new URLSearchParams();
    if (params.domainId) search.set("domain_id", params.domainId);
    if (params.limit) search.set("limit", String(params.limit));
    if (params.problemsOnly) {
      search.set("problems_only", "true");
    }
    const query = search.toString();
    return request<IngestionStatusResponse>(
      query
        ? `/ops/ingestion-status?${query}`
        : "/ops/ingestion-status",
    );
  },

  getGovernanceConfig(): Promise<GovernanceConfig> {
    return request<GovernanceConfig>("/configs");
  },

  updateGovernanceConfig(
    payload: GovernanceConfig,
  ): Promise<GovernanceConfig> {
    return request<GovernanceConfig>("/configs", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  listAtlasSessions(): Promise<AtlasSessionsResponse> {
    return request<AtlasSessionsResponse>("/atlas/sessions");
  },

  getAtlasSession(sessionId: string): Promise<AtlasSessionDetail> {
    return request<AtlasSessionDetail>(
      `/atlas/sessions/${encodeURIComponent(sessionId)}`,
    );
  },

  deleteAtlasSession(
    sessionId: string,
  ): Promise<{ deleted: boolean }> {
    return request<{ deleted: boolean }>(
      `/atlas/sessions/${encodeURIComponent(sessionId)}`,
      { method: "DELETE" },
    );
  },

  getAtlasAction(actionId: string): Promise<AtlasAction> {
    return request<AtlasAction>(
      `/atlas/actions/${encodeURIComponent(actionId)}`,
    );
  },

  listPendingAtlasActions(): Promise<AtlasPendingActionsResponse> {
    return request<AtlasPendingActionsResponse>(
      "/atlas/actions/pending",
    );
  },

  executeAtlasAction(
    actionId: string,
    decision: AtlasActionDecision,
    correctedText?: string | null,
    activeDomainIds?: string[] | null,
  ): Promise<AtlasAction> {
    return request<AtlasAction>(
      `/atlas/actions/${encodeURIComponent(actionId)}/execute`,
      {
        method: "POST",
        body: JSON.stringify({
          decision,
          corrected_text: correctedText ?? null,
          active_domain_ids: activeDomainIds ?? null,
        }),
      },
    );
  },

  getBackgroundJob(jobId: string): Promise<BackgroundJob> {
    return request<BackgroundJob>(
      `/background-jobs/${encodeURIComponent(jobId)}`,
    );
  },

  retryBackgroundJob(jobId: string): Promise<BackgroundJob> {
    return request<BackgroundJob>(
      `/background-jobs/${encodeURIComponent(jobId)}/retry`,
      { method: "POST" },
    );
  },

  cancelBackgroundJob(jobId: string): Promise<BackgroundJob> {
    return request<BackgroundJob>(
      `/background-jobs/${encodeURIComponent(jobId)}/cancel`,
      { method: "POST" },
    );
  },

  listBriefings(
    domainId?: string | null,
    limit = 20,
  ): Promise<BriefingsResponse> {
    const search = new URLSearchParams({ limit: String(limit) });
    if (domainId) search.set("domain_id", domainId);
    return request<BriefingsResponse>(
      `/briefings?${search.toString()}`,
    );
  },

  getLatestBriefing(
    domainId: string,
  ): Promise<LatestBriefingResponse> {
    const search = new URLSearchParams({ domain_id: domainId });
    return request<LatestBriefingResponse>(
      `/briefings/latest?${search.toString()}`,
    );
  },

  getCurrentBriefing(
    domainId: string,
  ): Promise<CurrentBriefingResponse> {
    const search = new URLSearchParams({ domain_id: domainId });
    return request<CurrentBriefingResponse>(
      `/briefings/current?${search.toString()}`,
    );
  },

  getBriefing(
    briefingId: string,
    afterSeq = 0,
    limit = 50,
  ): Promise<Briefing> {
    const search = new URLSearchParams({
      after_seq: String(afterSeq),
      limit: String(limit),
    });
    return request<Briefing>(
      `/briefings/${encodeURIComponent(briefingId)}?${search.toString()}`,
    );
  },

  getBriefingEntries(
    briefingId: string,
    afterSeq = 0,
    limit = 50,
    kind?: string,
  ): Promise<BriefingEntriesResponse> {
    const search = new URLSearchParams({
      after_seq: String(afterSeq),
      limit: String(limit),
    });
    if (kind) search.set("kind", kind);
    return request<BriefingEntriesResponse>(
      `/briefings/${encodeURIComponent(briefingId)}/entries?${search.toString()}`,
    );
  },

  getContentChanges(params: {
    domainId?: string | null;
    kinds?: string | null;
    days?: number;
    status?: string | null;
    limit?: number;
    offset?: number;
  }): Promise<ContentChangesResponse> {
    const search = new URLSearchParams({
      days: String(params.days ?? 30),
      limit: String(params.limit ?? 100),
      offset: String(params.offset ?? 0),
    });
    if (params.domainId) search.set("domain_id", params.domainId);
    if (params.kinds) search.set("kind", params.kinds);
    if (params.status) search.set("status", params.status);
    return request<ContentChangesResponse>(
      `/ops/content-changes?${search.toString()}`,
    );
  },

  deleteBriefing(
    briefingId: string,
  ): Promise<BriefingDeleteResponse> {
    return request<BriefingDeleteResponse>(
      `/briefings/${encodeURIComponent(briefingId)}`,
      { method: "DELETE" },
    );
  },
};

async function errorFromResponse(response: Response): Promise<ApiError> {
  let body: Envelope<unknown> | null = null;
  try {
    body = (await response.json()) as Envelope<unknown>;
  } catch {
    body = null;
  }
  return new ApiError(
    body?.message ?? `请求失败（HTTP ${response.status}）`,
    response.status,
    body?.code ?? response.status,
  );
}

function parseSseBlock(block: string): AtlasStreamEvent | null {
  let eventName = "message";
  const dataLines: string[] = [];
  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (!dataLines.length) return null;
  try {
    const data = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
    return { type: eventName, data };
  } catch {
    return null;
  }
}

export async function streamAtlasChat(
  payload: AtlasChatRequest,
  handlers: {
    onEvent: (event: AtlasStreamEvent) => void;
    signal?: AbortSignal;
  },
): Promise<void> {
  const response = await fetch(`${API_BASE}/atlas/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal: handlers.signal,
  });
  if (!response.ok) {
    throw await errorFromResponse(response);
  }
  if (!response.body) {
    throw new ApiError("服务未返回流式响应。", response.status, 50000);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = parseSseBlock(block);
        if (event) handlers.onEvent(event);
        boundary = buffer.indexOf("\n\n");
      }
    }
    const tail = parseSseBlock(buffer);
    if (tail) handlers.onEvent(tail);
  } finally {
    reader.releaseLock();
  }
}
