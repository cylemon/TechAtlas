import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  AtlasAction,
  AtlasActionDecision,
  BackgroundJobProgress,
  BackgroundJobStatus,
} from "../../lib/types";
import { ATLAS_ACTION_TITLES } from "./atlasLabels";

interface AtlasActionCardProps {
  action: AtlasAction;
  onExecute: (
    actionId: string,
    decision: AtlasActionDecision,
    correctedText?: string | null,
    activeDomainIds?: string[] | null,
  ) => Promise<AtlasAction>;
  disabled?: boolean;
}

const DECISION_LABELS: Record<string, string> = {
  CONFIRM_INGEST: "确认入库",
  CONFIRM_CORRECTED: "确认修正并入库",
  FORCED_INGEST: "强制入库",
  SKIP: "跳过",
  CONFIRM: "确认补全",
  CANCEL: "取消",
};

const STATUS_LABELS: Record<string, string> = {
  AWAITING_CONFIRMATION: "待确认",
  RUNNING: "执行中",
  COMPLETED: "已完成",
  FAILED: "执行失败",
  CANCELLED: "已取消",
};

const EDIT_ACTION_TYPES = new Set(["GRAPH_EDIT"]);

const LEGACY_ACTION_TYPES = new Set([
  "INTEL_SUBMISSION",
  "DOMAIN_METADATA_EDIT",
  "DOMAIN_REVISION",
  "BRIEFING_GENERATION",
]);

const PROGRESS_LABELS: Record<string, string> = {
  QUEUED: "排队中",
  GENERATING: "生成中",
  VALIDATING: "校验中",
  WRITING: "写入中",
  COMPLETED: "已完成",
  FAILED: "失败",
  CANCELLED: "已取消",
};

const FACT_VERDICT_LABELS: Record<string, string> = {
  PASSED: "通过",
  SUSPICIOUS_OR_ERROR: "存疑或错误",
  UNVERIFIED: "未验证",
};

const VALUE_VERDICT_LABELS: Record<string, string> = {
  HIGH_VALUE: "高价值",
  LOW_VALUE_OR_DUPLICATE: "低增量或重复",
};

interface ClaimView {
  claim: string;
  isAccurate: boolean;
  reason: string | null;
  url: string | null;
}

interface EvidenceView {
  title: string;
  url: string;
  host: string;
}

interface ChangeView {
  field: string;
  label: string;
  before: string | null;
  after: string | null;
}

interface SourceChangeView {
  id: string;
  name: string;
  status: string | null;
}

interface SourceChangesView {
  added: SourceChangeView[];
  removed: SourceChangeView[];
  claimed: SourceChangeView[];
  beforeCount: number | null;
  afterCount: number | null;
}

function changeViews(value: unknown): ChangeView[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" && item !== null,
    )
    .map((item) => ({
      field: typeof item.field === "string" ? item.field : "",
      label: typeof item.label === "string" ? item.label : "变更",
      before:
        typeof item.before === "string" && item.before.trim()
          ? item.before
          : null,
      after:
        typeof item.after === "string" && item.after.trim()
          ? item.after
          : null,
    }))
    .filter((item) => item.field);
}

function sourceChangeViews(value: unknown): SourceChangeView[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" && item !== null,
    )
    .map((item) => ({
      id: typeof item.id === "string" ? item.id : "",
      name:
        typeof item.name === "string" && item.name.trim()
          ? item.name
          : "未知信源",
      status:
        typeof item.status === "string" ? item.status : null,
    }))
    .filter((item) => item.id);
}

function sourceChangesView(value: unknown): SourceChangesView | null {
  if (!value || typeof value !== "object") return null;
  const data = value as Record<string, unknown>;
  return {
    added: sourceChangeViews(data.added),
    removed: sourceChangeViews(data.removed),
    claimed: sourceChangeViews(data.claimed),
    beforeCount: numeric(data.before_count),
    afterCount: numeric(data.after_count),
  };
}

function warningViews(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is string => typeof item === "string")
    .map((item) => item.trim())
    .filter(Boolean);
}

interface PreviewEntityView {
  name: string;
  entityType: string;
  definition: string | null;
  rationale: string | null;
}

interface PreviewRelationView {
  source: string;
  target: string;
  relationType: string;
  rationale: string | null;
}

function previewEntityViews(value: unknown): PreviewEntityView[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" && item !== null,
    )
    .map((item) => ({
      name: typeof item.name === "string" ? item.name : "",
      entityType:
        typeof item.entity_type === "string"
          ? item.entity_type
          : "",
      definition:
        typeof item.custom_definition === "string"
          ? item.custom_definition
          : null,
      rationale:
        typeof item.rationale === "string" ? item.rationale : null,
    }))
    .filter((item) => item.name);
}

function previewRelationViews(value: unknown): PreviewRelationView[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" && item !== null,
    )
    .map((item) => ({
      source: typeof item.source === "string" ? item.source : "",
      target: typeof item.target === "string" ? item.target : "",
      relationType:
        typeof item.relation_type === "string"
          ? item.relation_type
          : "",
      rationale:
        typeof item.rationale === "string" ? item.rationale : null,
    }))
    .filter((item) => item.source && item.target);
}

function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== "string" || !value) return null;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" || parsed.protocol === "https:"
      ? value
      : null;
  } catch {
    return null;
  }
}

function hostLabel(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

function claimViews(value: unknown): ClaimView[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" && item !== null,
    )
    .map((item) => ({
      claim: typeof item.claim === "string" ? item.claim : "",
      isAccurate: item.is_accurate === true,
      reason:
        typeof item.discrepancy_reason === "string"
          ? item.discrepancy_reason
          : null,
      url: safeHttpUrl(item.supporting_url),
    }))
    .filter((item) => item.claim);
}

function evidenceViews(value: unknown): EvidenceView[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" && item !== null,
    )
    .map((item) => {
      const url = safeHttpUrl(item.url);
      if (!url) return null;
      return {
        title:
          typeof item.title === "string" && item.title.trim()
            ? item.title
            : url,
        url,
        host: hostLabel(url),
      };
    })
    .filter((item): item is EvidenceView => item !== null);
}

function statusClass(status: string): string {
  if (status === "COMPLETED") return "text-verified";
  if (status === "FAILED") return "text-danger";
  if (status === "AWAITING_CONFIRMATION") return "text-review";
  return "text-muted";
}

function numeric(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value)
    ? value
    : null;
}

function targetText(entityCount: unknown, relationCount: unknown): string {
  const entities = numeric(entityCount);
  const relations = numeric(relationCount);
  if (entities === null && relations === null) return "由系统决定";
  const parts: string[] = [];
  if (entities !== null) parts.push(`${entities} 个节点`);
  if (relations !== null) parts.push(`${relations} 条关系`);
  return parts.join("、");
}

function isActiveJob(status: BackgroundJobStatus | null | undefined) {
  return status === "PENDING" || status === "RUNNING";
}

function decisionClass(decision: string): string {
  if (decision === "SKIP" || decision === "CANCEL") {
    return "bg-surface text-secondary hover:text-primary";
  }
  if (decision === "FORCED_INGEST") {
    return "bg-[var(--status-danger)] text-[var(--text-on-solid)] hover:opacity-90";
  }
  return "bg-brand text-[var(--text-on-solid)]";
}

function decisionLabel(
  actionType: string,
  decision: string,
): string {
  if (actionType === "DOMAIN_REVISION" && decision === "CONFIRM") {
    return "确认修订";
  }
  if (actionType === "GRAPH_EDIT" && decision === "CONFIRM") {
    return "确认";
  }
  if (EDIT_ACTION_TYPES.has(actionType) && decision === "CONFIRM") {
    return "确认修改";
  }
  return DECISION_LABELS[decision] ?? decision;
}

function ActionProgress({
  progress,
}: {
  progress: BackgroundJobProgress;
}) {
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-secondary">
          {PROGRESS_LABELS[String(progress.stage)] ??
            progress.stage ??
            "排队中"}
        </span>
        {numeric(progress.percent) !== null ? (
          <span className="font-mono text-muted">
            {Math.round(numeric(progress.percent) ?? 0)}%
          </span>
        ) : null}
      </div>
      <div className="h-1.5 overflow-hidden rounded-pill bg-subtle">
        <div
          className="h-full rounded-pill bg-brand transition-all"
          style={{
            width: `${Math.min(
              100,
              Math.max(0, numeric(progress.percent) ?? 0),
            )}%`,
          }}
        />
      </div>
      {progress.message ? (
        <p className="text-muted">{String(progress.message)}</p>
      ) : null}
    </div>
  );
}

export function AtlasActionCard({
  action,
  onExecute,
  disabled = false,
}: AtlasActionCardProps) {
  const [correctedText, setCorrectedText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [liveAction, setLiveAction] = useState(action);
  const queryClient = useQueryClient();

  useEffect(() => {
    setLiveAction(action);
  }, [action]);

  const currentAction = liveAction;
  const result = currentAction.result as {
    fact_check_verdict?: string;
    value_verdict?: string;
    fact_check_notes?: string;
    value_notes?: string;
    note?: string;
    claim_details?: unknown;
    web_evidence?: unknown;
    suggested_correction?: string | null;
    target_domain_ids?: unknown;
    target_domain_name?: string;
    target_name?: string;
    operation_label?: string;
    changes?: unknown;
    source_changes?: unknown;
    source_impact_note?: string;
    warnings?: unknown;
    charter_version?: number;
    write_marker?: string;
    write_marker_label?: string;
    evidence_note?: string;
    rationale?: string;
    applied?: boolean;
    mode_label?: string;
    requested_entity_count?: number | null;
    requested_relation_count?: number | null;
    existing_entity_count?: number;
    existing_relation_count?: number;
    enrichment_result?: Record<string, unknown> | null;
    preview_status?: string;
    preview_job_id?: string | null;
    preview_items?: {
      entities?: unknown;
      relations?: unknown;
    } | null;
    preview_output?: {
      can_bridge?: unknown;
      note?: unknown;
    } | null;
    preview_counts?: Record<string, unknown> | null;
    preview_error?: string | null;
    briefing_date?: string;
    sections?: string[];
    briefing_result?: Record<string, unknown> | null;
    progress?: BackgroundJobProgress | null;
    job_status?: BackgroundJobStatus | null;
  };
  const claims = claimViews(result.claim_details);
  const evidence = evidenceViews(result.web_evidence);
  const previewStatus =
    typeof result.preview_status === "string"
      ? result.preview_status
      : null;
  const previewEntities = previewEntityViews(
    result.preview_items?.entities,
  );
  const previewRelations = previewRelationViews(
    result.preview_items?.relations,
  );
  const previewError =
    typeof result.preview_error === "string"
      ? result.preview_error.trim()
      : "";
  const previewActive =
    previewStatus === "PENDING" || previewStatus === "RUNNING";
  const suggestedCorrection =
    typeof result.suggested_correction === "string"
      ? result.suggested_correction.trim()
      : "";
  const isLegacyAction = LEGACY_ACTION_TYPES.has(
    currentAction.action_type,
  );
  const canAct =
    !isLegacyAction &&
    currentAction.status === "AWAITING_CONFIRMATION" &&
    currentAction.options.length > 0;
  const needsCorrection =
    currentAction.options.includes("CONFIRM_CORRECTED");

  const jobStatus =
    currentAction.job_status ?? result.job_status ?? null;
  const progress =
    currentAction.progress ?? result.progress ?? null;
  const enrichmentResult = result.enrichment_result ?? null;
  const briefingResult = result.briefing_result ?? null;
  const changes = changeViews(result.changes);
  const sourceChanges = sourceChangesView(result.source_changes);
  const warnings = warningViews(result.warnings);
  const isEditAction = EDIT_ACTION_TYPES.has(
    currentAction.action_type,
  );
  const hasSourceChanges = Boolean(
    sourceChanges &&
      (sourceChanges.added.length > 0 ||
        sourceChanges.removed.length > 0 ||
        sourceChanges.claimed.length > 0),
  );
  const activeJob = isActiveJob(jobStatus);

  useEffect(() => {
    if (currentAction.status !== "COMPLETED") {
      return;
    }
    if (currentAction.action_type === "GRAPH_EDIT") {
      void queryClient.invalidateQueries({ queryKey: ["graph"] });
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
      return;
    }
    if (currentAction.action_type === "DOMAIN_REVISION") {
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
      void queryClient.invalidateQueries({ queryKey: ["data-sources"] });
      void queryClient.invalidateQueries({
        queryKey: ["domain-source-events"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["data-source-events"],
      });
      return;
    }
    if (jobStatus !== "COMPLETED") {
      return;
    }
    if (currentAction.action_type === "DOMAIN_ENRICHMENT") {
      void queryClient.invalidateQueries({ queryKey: ["graph"] });
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
    }
  }, [
    currentAction.action_type,
    currentAction.status,
    jobStatus,
    queryClient,
  ]);

  const shouldPoll =
    previewActive ||
    (Boolean(currentAction.job_id) &&
      currentAction.status === "RUNNING");

  useEffect(() => {
    if (!shouldPoll) return;
    let active = true;
    const timer = window.setInterval(() => {
      void api
        .getAtlasAction(currentAction.action_id)
        .then((next) => {
          if (active) setLiveAction(next);
        })
        .catch(() => {
          // Polling is best-effort; the card keeps its last state.
        });
    }, 2_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [
    currentAction.action_id,
    currentAction.job_id,
    currentAction.status,
    shouldPoll,
  ]);

  const run = async (decision: AtlasActionDecision) => {
    setBusy(true);
    setError(null);
    try {
      const updated = await onExecute(
        currentAction.action_id,
        decision,
        decision === "CONFIRM_CORRECTED"
          ? correctedText.trim()
          : null,
        null,
      );
      setLiveAction(updated);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "动作执行失败，请稍后重试。",
      );
    } finally {
      setBusy(false);
    }
  };

  const refreshAction = async () => {
    const next = await api.getAtlasAction(currentAction.action_id);
    setLiveAction(next);
  };

  const runJobCommand = async (command: "retry" | "cancel") => {
    if (!currentAction.job_id) return;
    setBusy(true);
    setError(null);
    try {
      if (command === "retry") {
        await api.retryBackgroundJob(currentAction.job_id);
      } else {
        await api.cancelBackgroundJob(currentAction.job_id);
      }
      await refreshAction();
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "后台任务操作失败，请稍后重试。",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      data-no-drag
      className="space-y-2.5 rounded-panel bg-subtle p-3.5 text-body"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold text-primary">
            {ATLAS_ACTION_TITLES[currentAction.action_type] ??
              currentAction.action_type}
          </div>
          <div className="truncate font-mono text-caption text-muted">
            {currentAction.action_id}
          </div>
        </div>
        <span
          className={`shrink-0 text-caption font-semibold ${statusClass(currentAction.status)}`}
        >
          {STATUS_LABELS[currentAction.status] ??
            currentAction.status}
        </span>
      </div>

      {isLegacyAction ? (
        <p className="rounded-control bg-surface px-2.5 py-2 text-caption leading-relaxed text-muted">
          该旧版操作已停用，历史记录仅作审计展示。领域编辑请在领域卡片中直接修改；简报生成请使用简报页按钮。
        </p>
      ) : null}

      {currentAction.action_type === "DOMAIN_ENRICHMENT" && (
        <div className="space-y-2 rounded-control bg-surface px-2.5 py-2 text-caption">
          <div className="grid grid-cols-1 gap-x-3 gap-y-1 sm:grid-cols-2">
            <span className="text-muted">
              目标领域：
              <span className="text-primary">
                {result.target_domain_name || "—"}
              </span>
            </span>
            <span className="text-muted">
              补全方式：
              <span className="text-primary">
                {result.mode_label || "LLM 推断"}
              </span>
            </span>
            <span className="text-muted">
              目标新增：
              <span className="text-primary">
                {targetText(
                  result.requested_entity_count,
                  result.requested_relation_count,
                )}
              </span>
            </span>
            <span className="text-muted">
              写入标记：
              <span className="text-[var(--status-inferred)]">
                {result.write_marker === "AI_INFERRED"
                  ? "AI 推断（无原文证据绑定）"
                  : result.write_marker || "AI 推断"}
              </span>
            </span>
          </div>

          {previewActive ? (
            <p className="text-caption text-muted">
              正在生成补全预览，完成后可查看具体节点与关系。
            </p>
          ) : null}
          {previewStatus === "FAILED" ? (
            <p className="text-caption text-danger">
              {previewError || "补全预览生成失败，请重新发起。"}
            </p>
          ) : null}
          {previewStatus === "READY" ? (
            <div className="space-y-1.5">
              <div className="font-semibold text-secondary">
                补全预览
              </div>
              {previewEntities.length === 0 &&
              previewRelations.length === 0 ? (
                <p className="text-caption text-muted">
                  没有可新增的节点或关系。
                </p>
              ) : (
                <ul className="space-y-1 pl-3 text-caption text-secondary">
                  {previewEntities.map((item, index) => (
                    <li key={`preview-entity-${index}`}>
                      <span className="font-semibold text-primary">
                        {item.name}
                      </span>
                      {item.entityType
                        ? `（${item.entityType}）`
                        : ""}
                      {item.definition
                        ? `：${item.definition}`
                        : item.rationale
                          ? `：${item.rationale}`
                          : ""}
                    </li>
                  ))}
                  {previewRelations.map((item, index) => (
                    <li key={`preview-relation-${index}`}>
                      <span className="font-semibold text-primary">
                        {item.source}
                      </span>
                      <span className="mx-1 text-muted">→</span>
                      <span className="font-semibold text-primary">
                        {item.target}
                      </span>
                      {item.relationType
                        ? `（${item.relationType}）`
                        : ""}
                      {item.rationale ? `：${item.rationale}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}

          {progress && <ActionProgress progress={progress} />}

          {enrichmentResult && (
            <div className="space-y-1">
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-muted">
                <span>
                  新增：
                  <span className="text-primary">
                    {numeric(enrichmentResult.added_entities) ?? 0} 节点 /{" "}
                    {numeric(enrichmentResult.added_relations) ?? 0} 关系
                  </span>
                </span>
                <span>
                  重复：
                  <span className="text-secondary">
                    {numeric(enrichmentResult.duplicates_count) ?? 0}
                  </span>
                </span>
                <span>
                  冲突：
                  <span className="text-secondary">
                    {numeric(enrichmentResult.conflicts_count) ?? 0}
                  </span>
                </span>
                <span>
                  孤岛剩余：
                  <span className="text-secondary">
                    {numeric(enrichmentResult.orphans_pending) ?? 0}
                  </span>
                </span>
              </div>
              {Array.isArray(enrichmentResult.conflicts) &&
                enrichmentResult.conflicts.length > 0 && (
                  <ul className="space-y-0.5 pl-3 text-muted">
                    {enrichmentResult.conflicts
                      .slice(0, 3)
                      .filter(
                        (item): item is Record<string, unknown> =>
                          typeof item === "object" &&
                          item !== null,
                      )
                      .map((item, index) => (
                        <li key={`${index}-${String(item.name)}`}>
                          <span className="text-secondary">
                            {String(item.name ?? "冲突项")}
                          </span>
                          ：{String(item.reason ?? "")}
                        </li>
                      ))}
                  </ul>
                )}
            </div>
          )}
        </div>
      )}

      {currentAction.action_type === "BRIEFING_GENERATION" && (
        <div className="space-y-2 rounded-control bg-surface px-2.5 py-2 text-caption">
          <div className="grid grid-cols-1 gap-x-3 gap-y-1 sm:grid-cols-2">
            <span className="text-muted">
              目标领域：
              <span className="text-primary">
                {result.target_domain_name || "—"}
              </span>
            </span>
            <span className="text-muted">
              生成日期：
              <span className="text-primary">
                {result.briefing_date || "确认当日"}
              </span>
            </span>
            <span className="text-muted">
              数据来源：
              <span className="text-primary">
                {result.mode_label || "业务表投影"}
              </span>
            </span>
            <span className="text-muted">
              输出：
              <span className="text-primary">
                {result.write_marker === "IMMUTABLE_SNAPSHOT"
                  ? "不可变快照"
                  : result.write_marker || "不可变快照"}
              </span>
            </span>
          </div>
          {Array.isArray(result.sections) &&
          result.sections.length > 0 ? (
            <p className="text-muted">
              板块：{result.sections.join(" · ")}
            </p>
          ) : null}
          {progress && <ActionProgress progress={progress} />}
          {briefingResult && (
            <div className="space-y-1">
              {briefingResult.skipped === true ? (
                <p className="text-secondary">
                  {briefingResult.reason === "EMPTY_WINDOW"
                    ? "本期无可报道变化，未生成空简报。"
                    : briefingResult.reason ===
                        "BRIEFING_EXISTS"
                      ? "今日已有简报，未重复生成。"
                      : "未生成新简报。"}
                </p>
              ) : (
                <p className="text-verified">
                  简报已生成：
                  <span className="font-mono text-secondary">
                    {String(briefingResult.briefing_id ?? "—")}
                  </span>
                  {briefingResult.briefing_date
                    ? ` · ${String(briefingResult.briefing_date)}`
                    : ""}
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {isEditAction && (
        <div className="space-y-2 rounded-control bg-surface px-2.5 py-2 text-caption">
          <div className="grid grid-cols-1 gap-x-3 gap-y-1 sm:grid-cols-2">
            <span className="text-muted">
              目标领域：
              <span className="text-primary">
                {result.target_domain_name || "—"}
              </span>
            </span>
            <span className="text-muted">
              操作：
              <span className="text-primary">
                {result.operation_label || "修改元数据"}
              </span>
            </span>
            <span className="text-muted sm:col-span-2">
              修改对象：
              <span className="text-primary">
                {result.target_name || "—"}
              </span>
            </span>
            <span className="text-muted">
              写入方式：
              <span
                className={
                  result.write_marker === "AI_INFERRED"
                    ? "text-[var(--status-inferred)]"
                    : "text-primary"
                }
              >
                {result.write_marker_label ||
                  (result.write_marker === "AI_INFERRED"
                    ? "AI 推断标记（无原文证据）"
                    : "用户确认修改（不新增原文证据）")}
              </span>
            </span>
          </div>

          {changes.length > 0 && (
            <div className="space-y-1.5">
              <div className="font-semibold text-secondary">
                变更预览
              </div>
              {changes.map((change) => (
                <div
                  key={change.field}
                  className="rounded-control bg-[var(--bg-canvas)] px-2.5 py-2"
                >
                  <div className="font-semibold text-secondary">
                    {change.label}
                  </div>
                  <div className="mt-0.5 max-h-28 space-y-0.5 overflow-y-auto">
                    {change.before !== null && (
                      <div className="whitespace-pre-wrap break-words text-muted">
                        原：{change.before}
                      </div>
                    )}
                    <div className="whitespace-pre-wrap break-words text-primary">
                      {change.before !== null ? "新：" : ""}
                      {change.after ?? "（清空）"}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {currentAction.action_type === "GRAPH_EDIT" &&
          previewStatus ? (
            <div className="space-y-1.5">
              <div className="font-semibold text-secondary">
                建议关系
              </div>
              {previewActive ? (
                <p className="text-caption text-muted">
                  正在推断与新节点相关的图谱关系…
                </p>
              ) : null}
              {previewStatus === "FAILED" ? (
                <p className="text-caption text-danger">
                  {previewError ||
                    "关系推断失败，节点确认后将保持孤立。"}
                </p>
              ) : null}
              {previewStatus === "READY" &&
              previewEntities.length === 0 &&
              previewRelations.length === 0 ? (
                <p className="text-caption text-muted">
                  暂无可靠关系建议，确认后节点将保持孤立。
                </p>
              ) : null}
              {previewStatus === "READY" &&
              (previewEntities.length > 0 ||
                previewRelations.length > 0) ? (
                <ul className="space-y-1 pl-3 text-caption text-secondary">
                  {previewEntities.map((item, index) => (
                    <li key={`graph-preview-node-${index}`}>
                      <span className="font-semibold text-primary">
                        {item.name}
                      </span>
                      {item.entityType
                        ? `（${item.entityType}）`
                        : ""}
                      {item.rationale
                        ? `：${item.rationale}`
                        : ""}
                    </li>
                  ))}
                  {previewRelations.map((item, index) => (
                    <li key={`graph-preview-relation-${index}`}>
                      <span className="font-semibold text-primary">
                        {item.source}
                      </span>
                      <span className="mx-1 text-muted">→</span>
                      <span className="font-semibold text-primary">
                        {item.target}
                      </span>
                      {item.relationType
                        ? `（${item.relationType}）`
                        : ""}
                      {item.rationale ? `：${item.rationale}` : ""}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}

          {sourceChanges && hasSourceChanges && (
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-secondary">
                  信源订阅变更
                </span>
                {sourceChanges.beforeCount !== null &&
                sourceChanges.afterCount !== null ? (
                  <span className="text-muted">
                    {sourceChanges.beforeCount} →{" "}
                    {sourceChanges.afterCount} 个
                  </span>
                ) : null}
              </div>
              {sourceChanges.added.length > 0 ? (
                <div className="rounded-control bg-[var(--bg-canvas)] px-2.5 py-2">
                  <div className="font-semibold text-verified">
                    新增订阅
                  </div>
                  {sourceChanges.added.map((source) => (
                    <div
                      key={`added-${source.id}`}
                      className="mt-0.5 text-primary"
                    >
                      + {source.name}
                      {source.status === "PAUSED" ? (
                        <span className="ml-1 text-muted">
                          （已暂停，不参与定时采集）
                        </span>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : null}
              {sourceChanges.removed.length > 0 ? (
                <div className="rounded-control bg-[var(--bg-canvas)] px-2.5 py-2">
                  <div className="font-semibold text-danger">
                    移除订阅
                  </div>
                  {sourceChanges.removed.map((source) => (
                    <div
                      key={`removed-${source.id}`}
                      className="mt-0.5 text-primary"
                    >
                      − {source.name}
                    </div>
                  ))}
                </div>
              ) : null}
              {sourceChanges.claimed.length > 0 ? (
                <div className="rounded-control bg-[var(--bg-canvas)] px-2.5 py-2">
                  <div className="font-semibold text-brand">
                    确认为你自己的订阅
                  </div>
                  {sourceChanges.claimed.map((source) => (
                    <div
                      key={`claimed-${source.id}`}
                      className="mt-0.5 text-primary"
                    >
                      {source.name}
                    </div>
                  ))}
                  <p className="mt-1 text-muted">
                    这些信源原由信源管理绑定，确认后将转为用户订阅，
                    后续自动审计不会解绑。
                  </p>
                </div>
              ) : null}
            </div>
          )}

          {warnings.length > 0 && (
            <div className="space-y-0.5 rounded-control bg-[var(--bg-canvas)] px-2.5 py-2 text-muted">
              {warnings.map((warning, index) => (
                <p key={`${index}-${warning}`}>· {warning}</p>
              ))}
            </div>
          )}

          {result.source_impact_note && (
            <p className="leading-relaxed text-muted">
              {result.source_impact_note}
            </p>
          )}

          {result.rationale && (
            <p className="leading-relaxed text-muted">
              修改理由：{result.rationale}
            </p>
          )}
          {result.evidence_note && (
            <p className="leading-relaxed text-muted">
              {result.evidence_note}
            </p>
          )}
        </div>
      )}

      {(result.fact_check_verdict || result.value_verdict) && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-caption text-secondary">
          {result.fact_check_verdict && (
            <span>
              事实核查：
              {FACT_VERDICT_LABELS[result.fact_check_verdict] ??
                result.fact_check_verdict}
            </span>
          )}
          {result.value_verdict && (
            <span>
              价值评估：
              {VALUE_VERDICT_LABELS[result.value_verdict] ??
                result.value_verdict}
            </span>
          )}
        </div>
      )}

      {result.fact_check_notes && (
        <p className="text-caption leading-relaxed text-secondary">
          {result.fact_check_notes}
        </p>
      )}
      {result.value_notes &&
        result.value_notes !== result.fact_check_notes && (
          <p className="text-caption leading-relaxed text-secondary">
            价值评估：{result.value_notes}
          </p>
        )}
      {result.note &&
        result.note !== result.fact_check_notes &&
        result.note !== result.value_notes && (
          <p className="text-caption leading-relaxed text-muted">
            {result.note}
          </p>
        )}

      {claims.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-caption font-semibold text-secondary">
            核验要点
          </div>
          {claims.map((claim, index) => (
            <div
              key={`${index}-${claim.claim}`}
              className="rounded-control bg-surface px-2.5 py-2 text-caption"
            >
              <div className="flex items-start gap-2">
                <span
                  className={
                    claim.isAccurate ? "text-verified" : "text-danger"
                  }
                >
                  {claim.isAccurate ? "✓" : "✗"}
                </span>
                <span className="min-w-0 flex-1 leading-relaxed text-secondary">
                  {claim.claim}
                </span>
                {claim.url ? (
                  <a
                    href={claim.url}
                    target="_blank"
                    rel="noreferrer"
                    className="shrink-0 font-medium text-brand hover:underline"
                  >
                    佐证 ↗
                  </a>
                ) : null}
              </div>
              {claim.reason ? (
                <p className="mt-1 pl-5 leading-relaxed text-muted">
                  {claim.reason}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}

      {evidence.length > 0 && (
        <div className="space-y-1">
          <div className="text-caption font-semibold text-secondary">
            检索依据
          </div>
          {evidence.map((item) => (
            <a
              key={item.url}
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="block truncate text-caption text-brand hover:underline"
              title={`${item.title} · ${item.host}`}
            >
              {item.title}
              <span className="ml-1 text-muted">· {item.host} ↗</span>
            </a>
          ))}
        </div>
      )}

      {currentAction.fact_check_record_id && (
        <div className="font-mono text-caption text-muted">
          审计记录 {currentAction.fact_check_record_id}
        </div>
      )}

      {canAct && (
        <div className="space-y-2 pt-1">
          {needsCorrection && suggestedCorrection && (
            <div className="rounded-control bg-surface px-2.5 py-2 text-caption">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <span className="font-semibold text-secondary">
                    建议修正：
                  </span>
                  <span className="leading-relaxed text-primary">
                    {suggestedCorrection}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setCorrectedText(suggestedCorrection)}
                  className="shrink-0 font-medium text-brand hover:underline"
                >
                  填入修正框
                </button>
              </div>
            </div>
          )}
          {needsCorrection && (
            <textarea
              value={correctedText}
              onChange={(event) => setCorrectedText(event.target.value)}
              placeholder="选择“确认修正并入库”时，请填写修正后的表述。"
              rows={2}
              className="w-full resize-none rounded-control bg-surface px-3 py-2 text-caption text-primary placeholder:text-muted focus:outline-none"
            />
          )}
          <div className="flex flex-wrap justify-end gap-2">
            {currentAction.options.map((option) => (
              <button
                key={option}
                type="button"
                disabled={
                  busy ||
                  disabled ||
                  (option === "CONFIRM_CORRECTED" &&
                    !correctedText.trim())
                }
                onClick={() => run(option as AtlasActionDecision)}
                className={`rounded-control px-3 py-1.5 text-caption font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${decisionClass(option)}`}
              >
                {busy
                  ? "处理中…"
                  : decisionLabel(
                      currentAction.action_type,
                      option,
                    )}
              </button>
            ))}
          </div>
        </div>
      )}

      {!canAct && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-caption text-muted">
          <span>
            {isLegacyAction
              ? "该旧版操作已停用，不能再执行。"
              : activeJob
                ? "后台任务执行中，可继续对话；进度会自动刷新。"
                : jobStatus === "FAILED"
                  ? "后台任务失败，可重试或取消。"
                  : currentAction.status === "CANCELLED"
                    ? "该动作已取消。"
                    : currentAction.status === "COMPLETED"
                      ? "该动作已完成。"
                      : "该动作已结束，无需再次确认。"}
          </span>
          <div className="flex shrink-0 gap-2">
            {!isLegacyAction && jobStatus === "FAILED" && (
              <button
                type="button"
                disabled={busy || disabled}
                onClick={() => void runJobCommand("retry")}
                className="rounded-control bg-surface px-2.5 py-1 font-semibold text-brand transition-colors hover:bg-[var(--bg-canvas)] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy ? "处理中…" : "重试任务"}
              </button>
            )}
            {!isLegacyAction &&
              (activeJob || jobStatus === "FAILED") && (
              <button
                type="button"
                disabled={busy || disabled}
                onClick={() => void runJobCommand("cancel")}
                className="rounded-control bg-surface px-2.5 py-1 font-semibold text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-danger disabled:cursor-not-allowed disabled:opacity-50"
              >
                取消任务
              </button>
            )}
          </div>
        </div>
      )}

      {currentAction.error_message && (
        <p className="text-caption text-danger">
          {currentAction.error_message}
        </p>
      )}
      {error && <p className="text-caption text-danger">{error}</p>}
    </div>
  );
}
