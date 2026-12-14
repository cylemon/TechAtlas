export type ProviderStatus =
  | "CONNECTED"
  | "NEEDS_RETEST"
  | "TEST_FAILED"
  | "NOT_CONFIGURED"
  | "NO_KEY_REQUIRED";

export type ModelKind = "CHAT" | "EMBEDDING";

export interface ProviderModel {
  model_id: string;
  display_name: string;
  is_custom: boolean;
  model_kind: ModelKind;
  enabled: boolean;
  is_selected: boolean;
  sort_order: number;
}

export interface Provider {
  provider_id: string;
  name: string;
  provider_type: string;
  requires_key: boolean;
  apply_url: string;
  apply_text: string;
  endpoint: string;
  has_key: boolean;
  api_key_hint: string | null;
  connected: boolean;
  needs_retest: boolean;
  last_test_ok: boolean | null;
  last_test_latency_ms: number | null;
  last_test_message: string | null;
  last_test_at: string | null;
  status: ProviderStatus;
  models: ProviderModel[];
}

export interface StartupDefault {
  provider_id: string;
  model_id: string;
}

export interface AvailableModel {
  provider_id: string;
  provider_name: string;
  model_id: string;
  display_name: string;
  is_startup_default: boolean;
}

export interface ProvidersSnapshot {
  providers: Provider[];
  startup_default: StartupDefault | null;
  available_models: AvailableModel[];
}

export interface EmbeddingStatus {
  configured: boolean;
  provider_id: string | null;
  model_id: string | null;
  provider_name: string | null;
  dimension: number | null;
  indexed_entity_count: number;
  total_entity_count: number;
  pending_entity_count: number;
  last_indexed_at: string | null;
  last_error: string | null;
}

export interface EmbeddingSelectionInput {
  provider_id: string;
  model_id: string;
}

export interface ModelIssue {
  model_id: string;
  suggestion: string | null;
}

export interface ModelAudit {
  performed: boolean;
  remote_models: string[];
  model_kinds: Record<string, ModelKind>;
  issues: ModelIssue[];
}

export interface TestResult {
  ok: boolean;
  latency_ms: number;
  message: string;
  model_audit: ModelAudit | null;
}

export interface TestProviderResponse {
  result: TestResult;
  snapshot: ProvidersSnapshot;
}

export interface RemoteModelsResponse {
  provider_id: string;
  models: string[];
  model_kinds: Record<string, ModelKind>;
}

export interface ModelDelta {
  model_id: string;
  display_name?: string;
  model_kind?: ModelKind;
  enabled?: boolean;
  is_selected?: boolean;
  deleted?: boolean;
}

export interface ProviderPatch {
  endpoint?: string;
  models?: ModelDelta[];
}

export interface ModelSelection {
  provider_id: string;
  model_id: string;
}

export type SearchToolProviderType = "TAVILY" | "SEARXNG";

export type SearchToolStatus =
  | "CONNECTED"
  | "UNTESTED"
  | "ERROR"
  | "DISABLED";

export interface SearchTool {
  id: string;
  name: string;
  provider_type: SearchToolProviderType;
  provider_name: string;
  endpoint: string;
  requires_key: boolean;
  has_key: boolean;
  api_key_hint: string | null;
  status: SearchToolStatus;
  is_enabled: boolean;
  last_test_at: string | null;
  last_latency_ms: number | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface SearchToolProviderSpec {
  provider_type: SearchToolProviderType;
  name: string;
  default_endpoint: string;
  requires_key: boolean;
  apply_url: string;
  apply_text: string;
  description: string;
  endpoint_placeholder: string;
}

export interface SearchToolsResponse {
  items: SearchTool[];
  providers: SearchToolProviderSpec[];
}

export interface SearchToolCreateInput {
  provider_type: SearchToolProviderType;
  name?: string;
  endpoint?: string;
  api_key?: string;
}

export interface SearchToolUpdateInput {
  name?: string;
  endpoint?: string;
  api_key?: string;
  status?: "UNTESTED" | "DISABLED";
}

export interface SearchToolTestResult {
  ok: boolean;
  latency_ms: number;
  message: string;
}

export interface SearchToolTestResponse {
  result: SearchToolTestResult;
  snapshot: SearchToolsResponse;
}

export type AtlasMessageKind =
  | "CHAT"
  | "ACTION"
  | "PROPOSAL_RESULT"
  | "SYSTEM_EVENT";

export interface ProposalReceipt {
  status?: string;
  judgment_id?: string | null;
  judgment_status?: string | null;
  candidate_id?: string | null;
  item_ids?: string[];
  trust?: "FACT" | "INFERRED" | null;
  web_verification?: {
    status?: string | null;
    reference_count?: number;
    evidence_count?: number;
    error_message?: string | null;
  };
  integration_status?: string | null;
  message?: string;
  reasons?: string[];
  tool_name?: string;
  degraded?: boolean;
}

export interface SystemEventMetadata {
  event_type?: string;
  payload?: Record<string, unknown>;
}

export type BackgroundJobStatus =
  | "PENDING"
  | "RUNNING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED";

export interface BackgroundJobProgress {
  stage?: string;
  percent?: number;
  message?: string | null;
  [key: string]: unknown;
}

export interface BackgroundJob {
  job_id: string;
  job_type: string;
  status: BackgroundJobStatus;
  trigger_source: string;
  action_id: string | null;
  domain_id: string | null;
  input: Record<string, unknown>;
  progress: BackgroundJobProgress;
  result: Record<string, unknown> | null;
  error_message: string | null;
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface BriefingDigestItem {
  entry_id?: string;
  text: string;
  domain_id: string;
  evidence_count: number;
}

export interface BriefingItem {
  text: string;
  citation: string;
  entry_id?: string;
  kind?: string;
  factuality?: string;
  status?: string;
  occurred_at?: string | null;
  created_at?: string | null;
  event_key?: string | null;
  resonance_count?: number;
  resonance_level?: "NORMAL" | "WATCH" | "CORE";
  payload?: Record<string, unknown>;
}

export interface BriefingSection {
  title: string;
  summary: string;
  factuality: string | null;
  items: BriefingItem[];
  citations: string[];
}

export interface BriefingCitation {
  label: string;
  kind: string;
  url?: string | null;
  secondary?: string | null;
}

export interface BriefingMeta {
  domain_id?: string;
  domain_name?: string;
  briefing_date?: string;
  period_start?: string;
  period_end?: string;
  generated_by_model?: string | null;
  counts?: Record<string, number>;
  has_changes?: boolean;
  previous_briefing_id?: string | null;
  guardrails?: string[];
}

export interface BriefingEntry {
  entry_id: string;
  seq: number;
  kind: string;
  factuality: string;
  title?: string | null;
  text: string;
  citation?: string | null;
  target_type?: string | null;
  target_id?: string | null;
  occurred_at?: string | null;
  created_at?: string | null;
  status: string;
  generated_by_model?: string | null;
  event_key?: string | null;
  resonance_count?: number;
  resonance_level?: "NORMAL" | "WATCH" | "CORE";
  accent_color?: string | null;
  subject_domain_name?: string | null;
  payload?: Record<string, unknown>;
}

export interface BriefingSummary {
  briefing_id: string;
  domain_id: string;
  domain_name: string | null;
  briefing_date: string;
  period_start: string;
  period_end: string;
  status: "LIVE" | "CLOSED" | string;
  title: string;
  digest: BriefingDigestItem[];
  entry_count: number;
  tech_entry_count: number;
  system_entry_count: number;
  created_at?: string | null;
  updated_at?: string | null;
  digest_updated_at?: string | null;
  closed_at?: string | null;
}

export interface Briefing extends BriefingSummary {
  news_scan: BriefingSection;
  core_progress: BriefingSection;
  cross_domain: BriefingSection;
  optional_commentary: BriefingSection | null;
  entries: BriefingEntry[];
  next_seq: number;
  has_more: boolean;
  citation_index: Record<string, BriefingCitation>;
  meta: BriefingMeta;
  generated_by_model: string | null;
  opened_by?: string | null;
  trigger_source?: string | null;
}

export interface ContentChangeCitation {
  label: string;
  kind: string;
  url?: string | null;
  secondary?: string | null;
}

export interface ContentChange {
  change_id: string;
  entry_id: string;
  seq: number;
  briefing_id: string;
  briefing_date: string;
  domain_id: string;
  domain_name: string | null;
  kind: string;
  factuality: string;
  title?: string | null;
  text: string;
  citation?: string | null;
  citation_entry?: ContentChangeCitation | null;
  target_type?: string | null;
  target_id?: string | null;
  occurred_at?: string | null;
  created_at?: string | null;
  status: string;
  payload: Record<string, unknown>;
}

export interface ContentChangesResponse {
  changes: ContentChange[];
  total: number;
  has_more: boolean;
  next_offset: number | null;
  days: number;
  kinds: string[];
}

export interface BriefingsResponse {
  briefings: BriefingSummary[];
}

export interface LatestBriefingResponse {
  briefing: Briefing | null;
}

export interface CurrentBriefingResponse {
  day: string;
  timezone: string;
  briefing: Briefing | null;
}

export interface BriefingEntriesResponse {
  entries: BriefingEntry[];
  next_seq: number;
  has_more: boolean;
  briefing: {
    status: string;
    updated_at?: string | null;
    digest_updated_at?: string | null;
    period_end?: string;
    entry_count?: number;
    counts?: Record<string, number>;
  };
}

export interface BriefingDeleteResponse {
  briefing_id: string;
  domain_id: string;
  briefing_date: string;
  deleted: boolean;
}

export interface AtlasAction {
  action_id: string;
  action_type: string;
  status: string;
  options: string[];
  input: Record<string, unknown>;
  result: Record<string, unknown>;
  fact_check_record_id: string | null;
  job_id?: string | null;
  job_status?: BackgroundJobStatus | null;
  progress?: BackgroundJobProgress | null;
  error_message: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AtlasMessage {
  message_id: number;
  role: "user" | "assistant" | "system";
  content: string;
  kind: AtlasMessageKind;
  provider_id: string | null;
  model_id: string | null;
  model_display_name: string | null;
  created_at?: string | null;
  metadata: Record<string, unknown>;
  action: AtlasAction | null;
}

export interface AtlasSessionSummary {
  session_id: string;
  title: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AtlasSessionDetail {
  session: AtlasSessionSummary;
  messages: AtlasMessage[];
}

export interface AtlasSessionsResponse {
  sessions: AtlasSessionSummary[];
}

export interface AtlasPendingAction {
  action_id: string;
  action_type: string;
  status: string;
  summary: string;
  session_id: string;
  session_title: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AtlasPendingActionsResponse {
  items: AtlasPendingAction[];
  total: number;
}

export interface AtlasChatRequest {
  session_id: string | null;
  message: string;
  attached_entity_ids?: string[];
  domain_id?: string | null;
  model_override?: ModelSelection | null;
}

export interface AtlasStreamEvent {
  type: string;
  data: Record<string, unknown>;
}

export type AtlasActionDecision =
  | "CONFIRM_INGEST"
  | "CONFIRM_CORRECTED"
  | "FORCED_INGEST"
  | "SKIP"
  | "CONFIRM"
  | "CANCEL";

export type DataSourceAdapterType =
  | "ARXIV"
  | "SEMANTIC_SCHOLAR"
  | "RSS_ATOM"
  | "GITHUB_TOPIC"
  | "WEB_MONITOR";

export type DataSourceStatus = "ACTIVE" | "PAUSED";

export type SourceCategory =
  | "OFFICIAL"
  | "ACADEMIC"
  | "CODE"
  | "MEDIA"
  | "COMMUNITY"
  | "STANDARD";

export type AuthorityTier = "PRIMARY" | "NORMAL";

export interface SourceCoverageCategory {
  count: number;
  active_count: number;
  good_count: number;
  status: "OK" | "THIN" | "MISSING";
}

export interface SourceCoverage {
  level: "NONE" | "GOOD" | "THIN";
  active_source_count: number;
  pending_source_count: number;
  core_target: number;
  core_count: number;
  required_categories: SourceCategory[];
  categories: Partial<Record<SourceCategory, SourceCoverageCategory>>;
  gaps: SourceCategory[];
  rejected_count: number;
  rejected_keys: string[];
}

export type DataSourceScheduleReason =
  | "SCHEDULED"
  | "NO_ACTIVE_DOMAIN"
  | "POOL_ONLY"
  | "PAUSED";

export interface DataSourceBoundDomain {
  id: string;
  name: string;
  is_active: boolean;
  bound_by: "USER" | "WORKFLOW";
  auto_managed: boolean;
  coverage_status: string;
  last_relevant_at: string | null;
  relevant_item_count: number;
  zero_relevance_streak: number;
  briefing_hit_count: number;
  last_briefing_hit_at: string | null;
}

export interface DataSourceActiveJob {
  job_id: string;
  trigger_source: "SCHEDULER" | "MANUAL";
  status: "PENDING" | "RUNNING";
  started_at: string | null;
}

export interface DataSource {
  id: string;
  name: string;
  adapter_type: DataSourceAdapterType;
  endpoint_or_query: string;
  adapter_config: Record<string, unknown>;
  source_category: SourceCategory;
  authority_tier: AuthorityTier;
  topics: string[];
  fetch_interval_sec: number;
  status: DataSourceStatus;
  created_by: "USER" | "WORKFLOW";
  auto_managed: boolean;
  validation_status: "VALID" | "UNVERIFIED" | "FAILED" | "PENDING";
  quality_score: number | null;
  last_validated_at: string | null;
  retired_at: string | null;
  retire_reason: string | null;
  last_attempt_at: string | null;
  last_fetched_at: string | null;
  last_error: string | null;
  consecutive_failures: number;
  consecutive_empty_fetches: number;
  scheduled: boolean;
  schedule_reason: DataSourceScheduleReason;
  bound_domains: DataSourceBoundDomain[];
  bound_domain_count: number;
  active_bound_domain_count: number;
  briefing_hit_count: number;
  active_job: DataSourceActiveJob | null;
}

export interface DataSourcesResponse {
  items: DataSource[];
}

export interface DataSourceJob {
  job_id: string;
  data_source_id: string;
  trigger_source: "SCHEDULER" | "MANUAL";
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  raw_item_count: number;
  new_source_count: number;
  dispatched_count: number;
  error_message: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface DataSourceCreateInput {
  name: string;
  adapter_type: DataSourceAdapterType;
  endpoint_or_query: string;
  adapter_config: Record<string, unknown>;
  source_category?: SourceCategory;
  authority_tier?: AuthorityTier;
  topics?: string[];
  fetch_interval_sec: number;
  status?: DataSourceStatus;
}

export interface DataSourceUpdateInput {
  name?: string;
  endpoint_or_query?: string;
  adapter_config?: Record<string, unknown>;
  source_category?: SourceCategory;
  authority_tier?: AuthorityTier;
  topics?: string[];
  fetch_interval_sec?: number;
  status?: DataSourceStatus;
}

export interface DeleteDataSourceResult {
  deleted_subscription_count: number;
}

export interface SourceBindingEvent {
  id: string;
  domain_id: string | null;
  candidate_id: string | null;
  data_source_id: string | null;
  source_name: string | null;
  action: string;
  actor: "USER" | "WORKFLOW" | "SYSTEM";
  reason: string | null;
  created_at: string | null;
}

export interface SourceBindingEventList {
  items: SourceBindingEvent[];
}

export interface SourceRejection {
  rejection_id: string;
  domain_id?: string | null;
  candidate_id?: string | null;
  source_key: string;
  data_source_id?: string | null;
  source_name?: string | null;
  adapter_type?: string | null;
  endpoint_or_query?: string | null;
  origin: "USER" | "WORKFLOW";
  reason?: string | null;
  created_at?: string | null;
  expires_at?: string | null;
}

export interface SourceRejectionList {
  items: SourceRejection[];
}

export interface SourceRejectionResult {
  rejection_id: string;
  source_key: string;
  data_source_id?: string | null;
  restored: boolean;
  re_evaluated: boolean;
  job_id?: string | null;
  job_status?: string | null;
}

export interface SourceReviewResult {
  job_id: string;
  status: string;
  job_type: string;
  candidate_id?: string | null;
  domain_id?: string | null;
}

export interface SourceEventUndoResult {
  event_id: string;
  undone: boolean;
  action: string;
  data_source_id: string;
  source_name: string | null;
  source_status: DataSourceStatus;
  onboarding_status: string;
}

export interface DomainChannel {
  id: string;
  name: string;
  adapter_type: DataSourceAdapterType;
  endpoint_or_query: string;
  source_category: SourceCategory;
  authority_tier: AuthorityTier;
  fetch_interval_sec: number;
  status: DataSourceStatus;
  bound_by: "USER" | "WORKFLOW";
  auto_managed: boolean;
  coverage_status: string;
  last_relevant_at: string | null;
  relevant_item_count: number;
  zero_relevance_streak: number;
  briefing_hit_count: number;
  last_briefing_hit_at: string | null;
}

export interface DomainProfileJob {
  job_id: string;
  status: BackgroundJobStatus;
  progress: BackgroundJobProgress;
  error_message: string | null;
  created_at?: string | null;
  finished_at?: string | null;
}

export interface DomainRefreshResult {
  sources_total?: number;
  sources_fetched?: number;
  sources_failed?: number;
  raw_item_count?: number;
  new_source_count?: number;
  dispatched_count?: number;
  requeued_failed_count?: number;
  analysis_processed?: number;
  analysis_done?: number;
  analysis_skipped?: number;
  analysis_failed?: number;
  entities_created?: number;
  relations_created?: number;
  pending_entity_count?: number;
  pending_relation_count?: number;
  pending_processing_count?: number;
  failed_processing_count?: number;
  failure_messages?: string[];
  sources?: DomainRefreshSourceResult[];
  [key: string]: unknown;
}

export interface DomainRefreshSourceResult {
  source_id: string;
  name: string;
  status?: string;
  reason?: string;
  error?: string | null;
  raw_item_count?: number;
  new_source_count?: number;
  dispatched_count?: number;
}

export interface DomainRefreshJob {
  job_id: string;
  status: BackgroundJobStatus;
  progress: BackgroundJobProgress;
  result: DomainRefreshResult | null;
  error_message: string | null;
  created_at?: string | null;
  finished_at?: string | null;
}

export interface DomainSourceJob {
  job_id: string;
  job_type: string;
  status: BackgroundJobStatus;
  progress: BackgroundJobProgress;
  result: Record<string, unknown> | null;
  error_message: string | null;
  created_at: string | null;
  finished_at: string | null;
}

export interface SeedDomain {
  id: string;
  name: string;
  description: string | null;
  aliases: string[];
  scope_includes: string[];
  scope_excludes: string[];
  keywords: string[];
  core_questions: string[];
  name_basis: string | null;
  creation_source: string;
  charter_version: number;
  onboarding_status: string;
  required_categories: SourceCategory[];
  source_coverage: SourceCoverage;
  is_active: boolean;
  accent_color: string | null;
  channels: DomainChannel[];
  channel_count: number;
  entity_count: number;
  non_root_entity_count: number;
  relation_count: number;
  briefing_count: number;
  profile_job: DomainProfileJob | null;
  refresh_job: DomainRefreshJob | null;
  source_job: DomainSourceJob | null;
  pending_admission_entity_count: number;
  pending_admission_relation_count: number;
  pending_processing_count: number;
  failed_processing_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface DomainsResponse {
  items: SeedDomain[];
}

export interface DomainUpdateInput {
  is_active?: boolean;
  name?: string;
  description?: string | null;
  aliases?: string[];
  scope_includes?: string[];
  scope_excludes?: string[];
  keywords?: string[];
  core_questions?: string[];
  required_categories?: SourceCategory[];
}

export type DomainNameFit =
  | "GOOD"
  | "TOO_BROAD"
  | "TOO_NARROW"
  | "OFF_SCOPE"
  | "UNCLEAR";

export type DomainNameVerdict =
  | "SUITABLE"
  | "NEEDS_ADJUSTMENT"
  | "UNSUITABLE";

export interface DomainNameConflict {
  domain_id: string;
  domain_name: string;
  match_type: string;
}

export interface DomainNameDeterministic {
  valid: boolean;
  unique: boolean;
  errors: string[];
  conflicts: DomainNameConflict[];
}

export interface DomainNameAssessment {
  verdict: DomainNameVerdict;
  fit: DomainNameFit;
  overlap_notes: string;
  marketing_risk: string;
  suggestions: string[];
  summary: string;
}

export interface DomainNameReview {
  verdict: DomainNameVerdict;
  changed: boolean;
  deterministic: DomainNameDeterministic;
  assessment: DomainNameAssessment | null;
  summary: string;
  degraded: boolean;
}

export interface DeleteDomainResult {
  deleted: boolean;
  deleted_entity_count: number;
  deleted_relation_count: number;
  deleted_evidence_link_count: number;
  deleted_briefing_count: number;
  deleted_candidate_count: number;
  deleted_subscription_count: number;
  deleted_processing_count: number;
  cancelled_job_count: number;
  cancelled_action_count: number;
}

export type GraphStatus = "VERIFIED" | "REJECTED";

export interface GraphNode {
  id: string;
  name: string;
  aliases: string[];
  entity_type: string;
  is_custom: boolean;
  custom_label: string | null;
  custom_definition: string | null;
  is_inferred: boolean;
  inference_rationale: string | null;
  proposed_by: string;
  is_orphan: boolean;
  is_root: boolean;
  status: string;
  confidence_score: number;
  self_consistency: number | null;
  evidence_grounding: number | null;
  ontology_alignment: number | null;
  degree: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface GraphEdge {
  id: string;
  source_entity_id: string;
  target_entity_id: string;
  relation_type: string;
  is_custom: boolean;
  custom_label: string | null;
  custom_definition: string | null;
  is_inferred: boolean;
  inference_rationale: string | null;
  proposed_by: string;
  superseded_by_relation_id: string | null;
  superseded_at: string | null;
  status: string;
  confidence_score: number;
  self_consistency: number | null;
  evidence_grounding: number | null;
  ontology_alignment: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface GraphLegendItem {
  key: string;
  label: string;
}

export interface GraphLegend {
  entity_types: GraphLegendItem[];
  edge_kinds: GraphLegendItem[];
}

export interface GraphDomain {
  id: string;
  name: string;
  entity_count: number;
}

export interface GraphResponse {
  domain_id: string | null;
  domain_name: string | null;
  domains: GraphDomain[];
  nodes: GraphNode[];
  edges: GraphEdge[];
  orphan_count: number;
  superseded_edge_count: number;
  legend: GraphLegend;
}

export interface GraphNodePosition {
  x: number;
  y: number;
}

export interface GraphPositionsResponse {
  domain_id: string;
  positions: Record<string, GraphNodePosition>;
  updated_at: string | null;
}

export interface GraphRelinkJob {
  job_id: string | null;
  status: BackgroundJobStatus;
  job_type: string;
  domain_id: string;
  scope: "DOMAIN" | "NEIGHBORHOOD";
  queued: boolean;
  entity_count: number;
}

export type GraphSearchMatchType = "vector" | "name";

export interface GraphSearchItem {
  entity_id: string;
  name: string;
  entity_type: string;
  is_custom: boolean;
  custom_label: string | null;
  domain_id: string;
  status: string;
  similarity_score: number;
  match_type: GraphSearchMatchType;
  degree: number;
  confidence_score: number;
  is_inferred: boolean;
  is_orphan: boolean;
  proposed_by: string;
}

export interface GraphSearchResponse {
  query: string;
  domain_id: string | null;
  items: GraphSearchItem[];
  degraded: boolean;
  mode: "vector" | "name_fallback";
  note: string | null;
  truncated: boolean;
}

export interface DomainBrief {
  id: string;
  name: string;
}

export interface EntityBrief {
  id: string;
  name: string;
  entity_type: string;
  is_custom: boolean;
  custom_label: string | null;
  status: string;
  is_inferred: boolean;
  proposed_by: string;
}

export interface RelationSummary {
  id: string;
  source_entity_id: string;
  target_entity_id: string;
  source_name: string | null;
  target_name: string | null;
  relation_type: string;
  is_custom: boolean;
  custom_label: string | null;
  is_inferred: boolean;
  proposed_by: string;
  superseded_by_relation_id: string | null;
  status: string;
  confidence_score: number;
}

export interface SourceBrief {
  id: string;
  source_kind: string;
  external_id: string | null;
  title: string | null;
  url: string | null;
  published_at: string | null;
  fetched_at: string | null;
  retention_state: string;
  saved_by_user: boolean;
}

export interface SourceFavoriteResult {
  source_id: string;
  saved_by_user: boolean;
  retention_state: string;
}

export interface EvidenceLinkDetail {
  id: string;
  target_type: string;
  target_id: string;
  source_id: string;
  evidence_quote: string | null;
  verification_url: string | null;
  source: SourceBrief | null;
}

export interface EntityDetail {
  entity: GraphNode;
  domain: DomainBrief;
  evidence_links: EvidenceLinkDetail[];
  relations: RelationSummary[];
}

export interface RelationDetail {
  relation: GraphEdge;
  source_entity: EntityBrief;
  target_entity: EntityBrief;
  domain: DomainBrief;
  evidence_links: EvidenceLinkDetail[];
}

export interface GraphEntityPatchInput {
  name?: string;
  entity_type?: string;
  aliases?: string[];
  custom_label?: string | null;
  custom_definition?: string | null;
  expected_updated_at?: string | null;
}

export interface GraphRelationPatchInput {
  relation_type?: string;
  custom_label?: string | null;
  custom_definition?: string | null;
  expected_updated_at?: string | null;
}

export interface GraphEditableChange {
  field: string;
  label: string;
  before: string | null;
  after: string | null;
}

export type ExecutionUnitType =
  | "AGENT"
  | "WORKFLOW"
  | "MODEL_TASK"
  | "MODEL_SERVICE";

export interface ExecutionUsageItem {
  unit_key: string;
  display_name: string;
  unit_type: ExecutionUnitType;
  group_label: string;
  work_unit: string;
  role: string;
  metrics_available: boolean;
  runs: number;
  running: number;
  succeeded: number;
  degraded: number;
  failed: number;
  cancelled: number;
  success_rate: number | null;
  avg_duration_ms: number | null;
  avg_model_duration_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  tokens_per_run: number | null;
  tokens_per_success: number | null;
  failed_tokens: number | null;
  token_runs: number;
  usage_missing_runs: number;
  last_run_at: string | null;
}

export interface RecentExecutionFailure {
  run_id: string;
  unit_key: string;
  display_name: string;
  unit_type: ExecutionUnitType;
  status: string;
  started_at: string | null;
  duration_ms: number | null;
  error_message: string | null;
  run_ref_type: string | null;
  run_ref_id: string | null;
}

export interface ExecutionUsageResponse {
  days: number;
  since: string;
  total_runs: number;
  total_tokens: number | null;
  usage_missing_runs: number;
  items: ExecutionUsageItem[];
  recent_failures: RecentExecutionFailure[];
}

export interface ExecutionRunItem {
  run_id: string;
  unit_key: string;
  display_name: string;
  unit_type: ExecutionUnitType;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  model_duration_ms: number | null;
  total_tokens: number | null;
  provider_id: string | null;
  model_id: string | null;
  run_ref_type: string | null;
  run_ref_id: string | null;
  error_message: string | null;
}

export interface ExecutionRunListResponse {
  days: number;
  since: string;
  truncated: boolean;
  items: ExecutionRunItem[];
}

export type IngestionIssueType =
  | "FETCH_FAILED"
  | "EMPTY_FETCH"
  | "STALLED"
  | "PAUSED_WITH_ERROR";

export type IngestionIssueSeverity = "danger" | "warning";

export interface IngestionSourceStatus {
  source_id: string;
  name: string | null;
  adapter_type: string;
  status: string;
  last_attempt_at: string | null;
  last_fetched_at: string | null;
  last_failed_job_at: string | null;
  last_error: string | null;
  consecutive_failures: number;
  consecutive_empty_fetches: number;
  schedule_reason: string;
  active_job_status: string | null;
  issue_type: IngestionIssueType | null;
  issue_severity: IngestionIssueSeverity | null;
  issue_message: string | null;
}

export interface IngestionRecentJob {
  job_id: string;
  source_id: string;
  source_name: string | null;
  trigger_source: string;
  status: string;
  raw_item_count: number;
  new_source_count: number;
  dispatched_count: number;
  error_message: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface IngestionFailedProcessing {
  domain_id: string;
  domain_name: string;
  source_id: string;
  source_title: string | null;
  attempts: number;
  last_error: string | null;
  next_retry_at: string | null;
  retryable: boolean;
  updated_at: string | null;
}

export interface IngestionStatusResponse {
  found: boolean;
  problems_only?: boolean;
  scope: {
    domain_id: string | null;
    domain_name: string | null;
  };
  summary: {
    data_source_count: number;
    active_source_count: number;
    paused_source_count: number;
    failing_source_count: number;
    problem_source_count: number;
    healthy_source_count: number;
    failed_source_count: number;
    empty_fetch_source_count: number;
    stalled_source_count: number;
    retrying_source_count: number;
    paused_with_error_count: number;
    active_job_count: number;
    processing_counts: Record<string, number>;
    stuck_processing_count: number;
    retrying_processing_count: number;
    exhausted_processing_count: number;
  };
  sources: IngestionSourceStatus[];
  sources_truncated: boolean;
  issues_truncated: boolean;
  failed_processing_truncated: boolean;
  recent_jobs: IngestionRecentJob[];
  failed_processing: IngestionFailedProcessing[];
  note: string | null;
}

export interface GraphEditResult {
  target_id: string;
  target_type: "ENTITY" | "RELATION";
  changes: GraphEditableChange[];
  updated_at: string;
}

export interface ScoutConfig {
  max_candidates_per_item: number;
}

export interface SourceConfig {
  zero_relevance_unbind_threshold: number;
  no_relevant_days: number;
  max_sources_per_domain: number;
  max_sources_per_category: number;
  cold_start_days: number;
  news_scan_include_patch: boolean;
  max_new_sources_per_day: number;
  max_audits_per_day: number;
  audit_interval_hours: number;
  discovery_search_api_enabled: boolean;
}

export interface GovernanceConfig {
  scout: ScoutConfig;
  source: SourceConfig;
}

export type CandidateStatus =
  | "PENDING_CONFIRMATION"
  | "PROMOTED"
  | "DELETED";

export type CandidateJudgmentStatus =
  | "JUDGING"
  | "ACCEPTED"
  | "REJECTED"
  | "NEEDS_FIX"
  | "RECLASSIFIED"
  | "FAILED"
  | "EXPIRED";

export interface CandidateJudgment {
  judgment_id: string;
  proposal_kind: string;
  origin: string;
  status: CandidateJudgmentStatus;
  verdict: string | null;
  reasons: string[];
  validation: Record<string, unknown>;
  web_verification: Record<string, unknown>;
  judged_at: string | null;
}

export type CandidateOrigin =
  | "CONVERSATION"
  | "SCOUT";

export type CandidateAdmissionDecision =
  | "DOMAIN"
  | "KNOWLEDGE_POINT"
  | "EXISTING_DOMAIN"
  | "DUPLICATE"
  | "INSUFFICIENT";

export type CandidateRecommendationLevel =
  | "HIGH"
  | "MEDIUM"
  | "EXPLORATORY";

export interface CandidateOriginDomain {
  domain_id: string;
  domain_name: string;
  scenario: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  is_deleted?: boolean;
}

export interface CandidateScoutEvidence {
  source_id: string;
  quote: string;
}

export interface CandidateSupportingSource {
  evidence_source_id: string;
  title: string | null;
  url: string | null;
  channel_id: string;
  channel_name: string | null;
  published_at: string | null;
  fetched_at: string | null;
}

export interface CandidateAdmission {
  decision?: CandidateAdmissionDecision;
  reasons?: string[];
  related_domain_id?: string | null;
  related_domain_name?: string | null;
  related_candidate_id?: string | null;
  checked_at?: string | null;
  mode?: string;
  hard_errors?: string[];
}

export interface CandidateValidation {
  hard_errors?: string[];
  charter_errors?: string[];
  admission_errors?: string[];
  warnings?: string[];
  ready?: boolean | null;
  failure?: string;
  user_edited_fields?: string[];
  mode?: string;
  checked_at?: string | null;
}

export interface CandidateSourceNeed {
  domain_name?: string;
  definition?: string;
  scope_includes?: string[];
  scope_excludes?: string[];
  keywords?: string[];
  preferred_adapters?: string[];
  query_hints?: string[];
  required_categories?: SourceCategory[];
  missing_categories?: SourceCategory[];
}

export interface CandidateSourcePlanItem {
  mode: "EXISTING" | "NEW";
  existing_source_id?: string | null;
  suggestion_id?: string | null;
  origin?: "USER" | "AGENT" | null;
  name: string;
  adapter_type: DataSourceAdapterType;
  endpoint_or_query: string;
  source_category?: SourceCategory;
  adapter_config?: Record<string, unknown>;
  fetch_interval_sec?: number;
  rationale?: string;
  validation_status?: string;
  quality_score?: number | null;
  probe_summary?: string;
  probed_at?: string | null;
}

export interface CandidateSourcePlan {
  items: CandidateSourcePlanItem[];
  status: string;
  rationale?: string;
  checked_at?: string;
  error?: string;
  required_categories?: SourceCategory[];
  missing_categories?: SourceCategory[];
}

export interface DuplicateHint {
  kind: "DOMAIN" | "CANDIDATE";
  id: string;
  name: string;
  similarity: number;
  matched_by?: string;
}

export interface DomainCandidate {
  id: string;
  candidate_name: string;
  normalized_key: string;
  accent_color: string | null;
  origins: CandidateOrigin[];
  origin_session_id: string | null;
  origin_context: Record<string, unknown>;
  duplicate_hints: DuplicateHint[];
  status: CandidateStatus;
  judgment_id: string | null;
  judgment_status: CandidateJudgmentStatus | null;
  rejudging: boolean;
  judgment: CandidateJudgment | null;
  description: string | null;
  aliases: string[];
  scope_includes: string[];
  scope_excludes: string[];
  keywords: string[];
  core_questions: string[];
  name_basis: string | null;
  curator_rationale: string | null;
  admission: CandidateAdmission;
  validation: CandidateValidation;
  source_need: CandidateSourceNeed;
  source_plan: CandidateSourcePlan;
  source_plan_status: string;
  user_rejected_source_ids: string[];
  duplicate_domain_id: string | null;
  duplicate_candidate_id: string | null;
  charter_version: number;
  curated_at: string | null;
  cross_domain_scenario: string | null;
  recommendation_level: CandidateRecommendationLevel;
  scout_confidence: number | null;
  scout_rationale: string | null;
  scout_evidence_quotes: CandidateScoutEvidence[];
  supporting_source_count: number;
  supporting_sources: CandidateSupportingSource[];
  origin_domains: CandidateOriginDomain[];
  promoted_domain_id: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  last_scouted_at: string | null;
}

export interface EvolutionOverview {
  items: DomainCandidate[];
  counts: Record<string, number>;
  origin_counts: Record<string, number>;
}

export interface CandidateSourcePlanInput {
  items: CandidateSourcePlanItem[];
  status?: string;
  rationale?: string;
  checked_at?: string;
  error?: string;
}

export interface CandidatePatchInput {
  candidate_name?: string;
  aliases?: string[];
  description?: string | null;
  scope_includes?: string[];
  scope_excludes?: string[];
  keywords?: string[];
  core_questions?: string[];
  required_categories?: SourceCategory[];
  source_plan?: CandidateSourcePlanInput;
  user_rejected_source_ids?: string[];
}

export interface CandidateRejudgeResult {
  candidate_id: string;
  job_id: string | null;
  status: string;
}

/** @deprecated Use CandidateRejudgeResult. */
export type CandidateCurateResult = CandidateRejudgeResult;

export interface CandidateCardPromoteInput {
  create_active: boolean;
  allow_no_sources?: boolean;
}

export interface CandidateDeleteResult {
  deleted: boolean;
  candidate_id: string;
}

export type KnowledgeIntegrationStatus =
  | "NOT_STARTED"
  | "RUNNING"
  | "READY"
  | "FAILED"
  | "REINTEGRATING"
  | "ACCEPTED"
  | "DELETED";

export interface KnowledgeIntegrationNode {
  temp_id: string;
  name: string;
  entity_type: string;
  rationale?: string | null;
  is_inferred?: boolean;
}

export interface KnowledgeIntegrationRelation {
  temp_id: string;
  source_ref: string;
  target_ref: string;
  source_name?: string | null;
  target_name?: string | null;
  relation_type: string;
  custom_label?: string | null;
  rationale?: string | null;
  is_inferred?: boolean;
}

export interface KnowledgeIntegrationPathStep {
  source_ref: string;
  target_ref: string;
  relation_type: string;
  source_id?: string | null;
  target_id?: string | null;
  source_name?: string | null;
  target_name?: string | null;
  rationale?: string | null;
}

export interface KnowledgeIntegrationPath {
  temp_id: string;
  steps: KnowledgeIntegrationPathStep[];
  rationale?: string | null;
  is_inferred?: boolean;
}

export interface KnowledgeIntegrationReplacement {
  temp_id: string;
  relation_id: string;
  replacement_steps: KnowledgeIntegrationPathStep[];
  rationale?: string | null;
  is_inferred?: boolean;
}

export interface KnowledgeIntegrationPreview {
  anchors: Array<{
    id: string;
    name: string;
    entity_type?: string | null;
    degree?: number;
    is_root?: boolean;
  }>;
  proposed_nodes: KnowledgeIntegrationNode[];
  proposed_relations: KnowledgeIntegrationRelation[];
  proposed_paths: KnowledgeIntegrationPath[];
  proposed_replacements: KnowledgeIntegrationReplacement[];
  scope?: Record<string, unknown>;
  model_mode?: string;
  mode?: "INTEGRATE" | "ORPHAN_ONLY";
  warnings?: string[];
  generated_at?: string | null;
}

export interface KnowledgeIntegration {
  status: KnowledgeIntegrationStatus;
  preview: KnowledgeIntegrationPreview | null;
  error_message: string | null;
  attempts: number;
  generated_at: string | null;
}

export interface KnowledgeEvidenceLink {
  quote: string | null;
  source_title: string | null;
  source_url: string | null;
}

export interface KnowledgeReference {
  title: string | null;
  url: string | null;
  snippet: string | null;
}

export interface KnowledgeJudgmentSummary {
  judgment_id: string;
  proposal_kind: string;
  origin: string;
  status: string;
  verdict: string | null;
  reasons: string[];
  warnings: string[];
  trust: string | null;
  created_at: string | null;
}

export interface KnowledgeCandidate {
  kind: "ENTITY" | "RELATION";
  id: string;
  domain_id: string | null;
  domain_name: string | null;
  status: "PENDING_CONFIRMATION";
  trust: "FACT" | "INFERRED";
  judgment_id: string | null;
  judgment: KnowledgeJudgmentSummary | null;
  name: string | null;
  entity_type: string | null;
  custom_label: string | null;
  custom_definition: string | null;
  aliases: string[];
  source_entity_id: string | null;
  target_entity_id: string | null;
  source_name: string | null;
  target_name: string | null;
  source_status: string | null;
  target_status: string | null;
  source_is_existing: boolean;
  target_is_existing: boolean;
  anchor_names: string[];
  pending_relation_count: number;
  relation_type: string | null;
  confidence_score: number;
  evidence_count: number;
  evidence_quotes: string[];
  evidence_links: KnowledgeEvidenceLink[];
  references: KnowledgeReference[];
  inline_issues: string[];
  integration: KnowledgeIntegration | null;
  created_at: string | null;
}

export interface KnowledgeCandidateList {
  domain_id: string | null;
  items: KnowledgeCandidate[];
  counts: {
    entities: number;
    relations: number;
    integration_ready?: number;
    integration_running?: number;
    integration_failed?: number;
    [key: string]: number | undefined;
  };
}

export interface KnowledgeItemDecision {
  item_type: "ENTITY" | "RELATION";
  item_id: string;
  mode: "INTEGRATE" | "ORPHAN_ONLY";
  accepted_proposal_ids?: string[] | null;
}

export interface KnowledgeDecisionInput {
  entity_ids: string[];
  relation_ids: string[];
  decisions?: KnowledgeItemDecision[];
}

export interface KnowledgeAcceptResult {
  accepted_entity_ids: string[];
  accepted_relation_ids: string[];
  co_proposed_entity_ids: string[];
  created_entity_ids: string[];
  created_relation_ids: string[];
  replacement_relation_ids: string[];
  replaced_relation_ids: string[];
  warnings: string[];
  bridge_job_id: string | null;
  bridge_entity_count: number;
  relink_job_id: string | null;
}

export interface KnowledgeRejectResult {
  rejected_entity_ids: string[];
  rejected_relation_ids: string[];
}

export interface KnowledgeCandidatePatchInput {
  name?: string;
  aliases?: string[];
  entity_type?: string;
  relation_type?: string;
  custom_label?: string | null;
  custom_definition?: string | null;
  integration_preview?: KnowledgeIntegrationPreview;
}

export interface KnowledgeIntegrationRetryResult {
  item_type: "ENTITY" | "RELATION";
  item_id: string;
  job_id: string | null;
  status: string;
}
