import { useEffect, useState, type CSSProperties } from "react";

import type {
  ExecutionRunListResponse,
  ExecutionUsageItem,
  ExecutionUsageResponse,
  IngestionIssueSeverity,
  IngestionIssueType,
  IngestionSourceStatus,
  RecentExecutionFailure,
} from "../../lib/types";
import { useDomains } from "../domains/queries";
import { ContentChangesSection } from "./ContentChangesSection";
import {
  useExecutionRuns,
  useExecutionUsage,
  useIngestionStatus,
} from "./queries";

type ObservabilityTab = "runtime" | "changes";

const TABS: Array<{ id: ObservabilityTab; label: string }> = [
  { id: "changes", label: "内容变更" },
  { id: "runtime", label: "运行状态" },
];

const EXECUTION_GRID =
  "grid-cols-[minmax(0,1.7fr)_72px_76px_92px_132px_120px]";
const FLAT_PANEL_STYLE: CSSProperties = { borderRadius: 0 };
const MAIN_GROUPS = [
  "前台 Agent",
  "后台工作流",
  "Atlas 子流程",
];

// The backend serializes UTC datetimes without a timezone suffix (SQLite
// stores UTC as naive DATETIME). Treat such values as UTC instead of local,
// then render them as Beijing time so run times match the collection clock.
function normalizeBackendTime(value: string): string {
  return /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(normalizeBackendTime(value));
  if (Number.isNaN(date.getTime())) return "—";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const part = (type: string) =>
    parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")} ${part(
    "hour",
  )}:${part("minute")}`;
}

function formatDuration(value: number): string {
  if (value <= 0) return "—";
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(1)} 秒`;
}

function formatTokenCount(value: number | null): string {
  if (value === null) return "—";
  if (value >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)}M`;
  }
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(value);
}

function percent(value: number | null): string {
  if (value === null) return "—";
  return `${Math.round(value * 100)}%`;
}

const INGESTION_ISSUE_LABELS: Record<IngestionIssueType, string> = {
  FETCH_FAILED: "抓取失败",
  EMPTY_FETCH: "抓取空结果",
  STALLED: "抓取停滞",
  PAUSED_WITH_ERROR: "暂停且报错",
};

const INGESTION_ISSUE_TONE: Record<IngestionIssueSeverity, string> = {
  danger: "text-danger",
  warning: "text-[var(--status-review)]",
};

function ingestionIssueLabel(source: IngestionSourceStatus): string {
  return source.issue_type
    ? INGESTION_ISSUE_LABELS[source.issue_type]
    : "需关注";
}

function ExecutionUnitRow({
  item,
  days,
  expanded,
  onToggle,
  runs,
  runsLoading,
  runsError,
}: {
  item: ExecutionUsageItem;
  days: number;
  expanded: boolean;
  onToggle: () => void;
  runs: ExecutionRunListResponse | undefined;
  runsLoading: boolean;
  runsError: boolean;
}) {
  const unavailable = !item.metrics_available;
  const zero = item.runs === 0;
  const tokenLimited =
    !unavailable && item.usage_missing_runs > 0;
  const muted = unavailable || zero;
  const canInspect =
    !unavailable && (item.failed > 0 || item.degraded > 0);
  const anomalyCount = item.failed + item.degraded;
  return (
    <>
      <div
        className={`atlas-staging-row grid ${EXECUTION_GRID} gap-3 border-b border-[var(--border-default)]/70 px-4 py-2.5 text-caption last:border-b-0 ${
          muted ? "text-muted" : "text-secondary"
        }`}
      >
        <div className="min-w-0">
          <div
            className={`truncate font-semibold ${
              muted ? "text-muted" : "text-primary"
            }`}
          >
            {item.display_name}
          </div>
          <div className="mt-0.5 truncate text-muted">
            {unavailable
              ? "统计未接入"
              : `${item.work_unit}${
                  zero
                    ? ` · 近 ${days} 天未运行`
                    : item.running > 0
                      ? ` · 运行中 ${item.running}`
                      : ""
                }`}
          </div>
          {!unavailable && (item.failed > 0 || item.degraded > 0) ? (
            <div className="mt-0.5 flex flex-wrap gap-2">
              {item.failed > 0 ? (
                <span className="font-semibold text-danger">
                  失败 {item.failed}
                </span>
              ) : null}
              {item.degraded > 0 ? (
                <span className="font-semibold text-[var(--status-review)]">
                  降级 {item.degraded}
                </span>
              ) : null}
            </div>
          ) : null}
          {canInspect ? (
            <button
              type="button"
              onClick={onToggle}
              className="mt-1 text-caption font-semibold text-brand hover:underline"
            >
              {expanded ? "收起异常" : `查看异常（${anomalyCount}）`}
            </button>
          ) : null}
        </div>
        <span className="text-right font-mono tabular-nums">
          {unavailable ? "—" : item.runs}
        </span>
        <span
          className={`text-right font-mono tabular-nums ${
            !unavailable && item.failed > 0 ? "text-danger" : ""
          }`}
        >
          {unavailable ? "—" : percent(item.success_rate)}
        </span>
        <span className="text-right font-mono tabular-nums">
          {unavailable || item.avg_duration_ms === null
            ? "—"
            : formatDuration(item.avg_duration_ms)}
        </span>
        <span
          className="text-right font-mono tabular-nums"
          title={
            tokenLimited
              ? `${item.usage_missing_runs} 次运行未返回 Token 用量`
              : undefined
          }
        >
          <span className="block">
            {unavailable
              ? "—"
              : formatTokenCount(item.total_tokens)}
            {tokenLimited && item.total_tokens !== null ? "*" : ""}
          </span>
          {!unavailable && item.total_tokens !== null ? (
            <span className="mt-0.5 block text-muted">
              入 {formatTokenCount(item.prompt_tokens)} / 出{" "}
              {formatTokenCount(item.completion_tokens)}
            </span>
          ) : null}
          {!unavailable && item.tokens_per_success !== null ? (
            <span className="mt-0.5 block text-muted">
              每成功{" "}
              {formatTokenCount(
                Math.round(item.tokens_per_success),
              )}
            </span>
          ) : null}
          {!unavailable &&
          item.failed_tokens !== null &&
          item.failed_tokens > 0 ? (
            <span className="mt-0.5 block font-semibold text-danger">
              失败消耗 {formatTokenCount(item.failed_tokens)}
            </span>
          ) : null}
          {tokenLimited ? (
            <span className="mt-0.5 block text-muted">
              缺用量 {item.usage_missing_runs} 次
            </span>
          ) : null}
        </span>
        <span className="text-right font-mono tabular-nums">
          {unavailable
            ? "—"
            : item.last_run_at
              ? formatTime(item.last_run_at)
              : "—"}
        </span>
      </div>

      {expanded ? (
        <div className="border-b border-[var(--border-default)]/70 bg-[var(--bg-canvas)]/40 px-4 py-3 text-caption">
          {runsLoading ? (
            <p className="text-muted">正在加载异常运行…</p>
          ) : runsError ? (
            <p className="text-danger">异常运行加载失败。</p>
          ) : !runs || runs.items.length === 0 ? (
            <p className="text-muted">没有可展示的异常运行。</p>
          ) : (
            <div className="space-y-2">
              {runs.items.map((run) => {
                const failed = run.status === "FAILED";
                return (
                  <div
                    key={run.run_id}
                    className="border border-[var(--border-default)] bg-surface px-3 py-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span
                        className={
                          failed
                            ? "font-semibold text-danger"
                            : "font-semibold text-[var(--status-review)]"
                        }
                      >
                        {failed ? "失败" : "降级"}
                      </span>
                      <span className="text-muted">
                        {formatTime(run.started_at)}
                      </span>
                    </div>
                    <p
                      className={`mt-0.5 ${
                        failed ? "text-danger" : "text-secondary"
                      }`}
                    >
                      {run.error_message || "未记录错误原因。"}
                    </p>
                    <div className="mt-0.5 text-muted">
                      {run.duration_ms === null
                        ? "耗时 —"
                        : formatDuration(run.duration_ms)}
                      {run.model_duration_ms === null
                        ? ""
                        : ` · 模型 ${formatDuration(
                            run.model_duration_ms,
                          )}`}
                      {run.total_tokens === null
                        ? ""
                        : ` · ${formatTokenCount(
                            run.total_tokens,
                          )} tokens`}
                      {run.run_ref_type || run.run_ref_id
                        ? ` · 关联 ${
                            run.run_ref_type || "运行"
                          } · ${run.run_ref_id || "—"}`
                        : ""}
                    </div>
                  </div>
                );
              })}
              {runs.truncated ? (
                <p className="text-muted">
                  仅显示最近 {runs.items.length} 条异常运行。
                </p>
              ) : null}
            </div>
          )}
        </div>
      ) : null}
    </>
  );
}

function ExecutionUnitPanel({
  items,
  days,
  expandedUnit,
  onToggle,
  runs,
  runsLoading,
  runsError,
}: {
  items: ExecutionUsageItem[];
  days: number;
  expandedUnit: string | null;
  onToggle: (unitKey: string) => void;
  runs: ExecutionRunListResponse | undefined;
  runsLoading: boolean;
  runsError: boolean;
}) {
  return (
    <div className="atlas-staging-group" style={FLAT_PANEL_STYLE}>
      <div
        className={`grid ${EXECUTION_GRID} gap-3 border-b border-[var(--border-default)] bg-subtle px-4 py-2.5 text-caption font-semibold text-secondary`}
      >
        <span>执行单元</span>
        <span className="text-right">工作次数</span>
        <span className="text-right">成功率</span>
        <span className="text-right">平均耗时</span>
        <span className="text-right">Token</span>
        <span className="text-right">最近运行</span>
      </div>
      {items.map((item) => {
        const expanded = expandedUnit === item.unit_key;
        return (
          <ExecutionUnitRow
            key={item.unit_key}
            item={item}
            days={days}
            expanded={expanded}
            onToggle={() => onToggle(item.unit_key)}
            runs={expanded ? runs : undefined}
            runsLoading={expanded && runsLoading}
            runsError={expanded && runsError}
          />
        );
      })}
    </div>
  );
}

function RecentFailures({
  items,
}: {
  items: RecentExecutionFailure[];
}) {
  if (items.length === 0) return null;
  return (
    <div className="space-y-2">
      <h4 className="text-caption font-semibold text-secondary">
        最近异常
      </h4>
      <div
        className="atlas-staging-group divide-y divide-[var(--border-default)]/70"
        style={FLAT_PANEL_STYLE}
      >
        {items.map((item) => {
          const failed = item.status === "FAILED";
          return (
            <div
              key={item.run_id}
              className="atlas-staging-row px-4 py-3 text-caption"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-primary">
                  {item.display_name}
                </span>
                <span
                  className={
                    failed
                      ? "font-semibold text-danger"
                      : "font-semibold text-[var(--status-review)]"
                  }
                >
                  {failed ? "失败" : "降级"}
                </span>
              </div>
              <p
                className={`mt-0.5 ${
                  failed ? "text-danger" : "text-secondary"
                }`}
              >
                {item.error_message || "未记录错误原因。"}
              </p>
              <div className="mt-0.5 text-muted">
                {formatTime(item.started_at)}
                {item.duration_ms === null
                  ? ""
                  : ` · ${formatDuration(item.duration_ms)}`}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ExecutionUsageSection({
  data,
  days,
  loading,
  error,
}: {
  data: ExecutionUsageResponse | undefined;
  days: number;
  loading: boolean;
  error: boolean;
}) {
  const [expandedUnit, setExpandedUnit] = useState<
    string | null
  >(null);
  const runs = useExecutionRuns(expandedUnit, days);
  if (loading) {
    return (
      <p className="text-caption text-muted">
        正在加载执行单元工作量…
      </p>
    );
  }
  if (error) {
    return (
      <p className="text-caption text-danger">
        执行单元工作量加载失败。
      </p>
    );
  }
  if (!data || data.items.length === 0) {
    return (
      <p className="text-caption text-muted">
        暂无执行单元运行数据。
      </p>
    );
  }

  const groups = new Map<string, ExecutionUsageItem[]>();
  for (const item of data.items) {
    const list = groups.get(item.group_label) ?? [];
    list.push(item);
    groups.set(item.group_label, list);
  }
  const otherItems = groups.get("其他模型调用") ?? [];
  const toggleUnit = (unitKey: string) => {
    setExpandedUnit((current) =>
      current === unitKey ? null : unitKey,
    );
  };

  return (
    <div className="space-y-4">
      {MAIN_GROUPS.map((label) => {
        const items = groups.get(label) ?? [];
        if (items.length === 0) return null;
        return (
          <div key={label} className="space-y-2">
            <h4 className="text-caption font-semibold text-secondary">
              {label}
            </h4>
            <ExecutionUnitPanel
              items={items}
              days={days}
              expandedUnit={expandedUnit}
              onToggle={toggleUnit}
              runs={runs.data}
              runsLoading={runs.isLoading}
              runsError={runs.isError}
            />
          </div>
        );
      })}

      {otherItems.length > 0 ? (
        <details
          className="overflow-hidden border border-[var(--border-default)]"
          style={FLAT_PANEL_STYLE}
        >
          <summary className="cursor-pointer list-none bg-subtle px-4 py-2.5 text-caption font-semibold text-secondary">
            其他模型调用（非 Agent）
          </summary>
          <div className="border-t border-[var(--border-default)]">
            <ExecutionUnitPanel
              items={otherItems}
              days={days}
              expandedUnit={expandedUnit}
              onToggle={toggleUnit}
              runs={runs.data}
              runsLoading={runs.isLoading}
              runsError={runs.isError}
            />
          </div>
        </details>
      ) : null}

      <RecentFailures items={data.recent_failures} />

      <p className="text-caption leading-relaxed text-muted">
        Token 来自模型返回的 usage；供应商未回传时显示 —。每成功用量按成功运行的 Token 均值，失败消耗仅统计失败运行。耗时为各执行单元的墙钟时间，嵌套或并行调用可能重叠，不可跨单元相加。
      </p>
    </div>
  );
}

function MetricCard({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone: "danger" | "warning";
}) {
  const accent =
    tone === "danger"
      ? "var(--status-danger)"
      : "var(--status-review)";
  const valueClass =
    tone === "danger"
      ? "text-danger"
      : "text-[var(--status-review)]";
  return (
    <div
      className="atlas-card atlas-candidate-card p-4 pl-5"
      style={{ "--candidate-accent": accent } as CSSProperties}
    >
      <div className="text-caption font-medium text-muted">
        {label}
      </div>
      <div
        className={`mt-1 font-mono text-title font-bold ${valueClass}`}
      >
        {value}
      </div>
    </div>
  );
}

export function ObservabilityPage({
  requestedTab,
}: {
  requestedTab?: {
    tab: ObservabilityTab;
    nonce: number;
    domainId?: string | null;
  } | null;
}) {
  const [tab, setTab] = useState<ObservabilityTab>("changes");
  const [domainId, setDomainId] = useState<string | null>(null);
  const [days, setDays] = useState(30);

  useEffect(() => {
    if (requestedTab) setTab(requestedTab.tab);
  }, [requestedTab?.nonce]);

  const domainsQuery = useDomains();
  const executionUsage = useExecutionUsage(days);
  const ingestion = useIngestionStatus(domainId);

  const domains = domainsQuery.data?.items ?? [];
  const status = ingestion.data;
  const summary = status?.summary;
  const allIssueCards: Array<{
    key: string;
    label: string;
    value: number;
    tone: "danger" | "warning";
  }> = summary
    ? [
        {
          key: "failed-source",
          label: "失败信源",
          value: summary.failed_source_count,
          tone: "danger",
        },
        {
          key: "empty-fetch-source",
          label: "空结果信源",
          value: summary.empty_fetch_source_count,
          tone: "warning",
        },
        {
          key: "stalled-source",
          label: "停滞信源",
          value: summary.stalled_source_count,
          tone: "warning",
        },
        {
          key: "paused-error-source",
          label: "暂停且报错",
          value: summary.paused_with_error_count,
          tone: "warning",
        },
        {
          key: "exhausted-processing",
          label: "失败处理（已耗尽）",
          value: summary.exhausted_processing_count,
          tone: "danger",
        },
        {
          key: "stuck-processing",
          label: "积压超时",
          value: summary.stuck_processing_count,
          tone: "warning",
        },
      ]
    : [];
  const issueCards = allIssueCards.filter(
    (card) => card.value > 0,
  );
  const exhaustedRows =
    status?.failed_processing.filter((item) => !item.retryable) ??
    [];
  const retryingProcessing =
    summary?.retrying_processing_count ?? 0;
  const retryingSources = summary?.retrying_source_count ?? 0;
  const hasManualIssues = issueCards.length > 0;
  const noIngestionData =
    Boolean(status?.found) &&
    summary?.data_source_count === 0 &&
    Object.values(summary?.processing_counts ?? {}).every(
      (value) => value === 0,
    );
  const healthySourceContext =
    summary && summary.data_source_count > 0
      ? summary.problem_source_count > 0
        ? `共 ${summary.data_source_count} 个信源，${summary.problem_source_count} 个需关注，其余 ${summary.healthy_source_count} 个无需关注（已隐藏）。`
        : `共 ${summary.data_source_count} 个信源，当前没有需关注的异常。`
      : "当前范围内没有信源。";

  return (
    <div className="flex h-full flex-col bg-canvas">
      <div className="mx-auto flex w-full max-w-[1440px] items-center justify-between gap-4 px-6 py-3.5">
        <div className="flex items-center gap-6 overflow-x-auto">
          {TABS.map((item) => {
            const active = item.id === tab;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`shrink-0 border-b-2 py-2 text-body transition-colors ${
                  active
                    ? "border-[var(--color-brand)] font-bold text-brand"
                    : "border-transparent font-medium text-secondary hover:text-primary"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      <div className="mx-auto w-full max-w-[1440px] flex-1 overflow-y-auto px-6 pb-10">
        {tab === "runtime" ? (
          <div className="space-y-6">
            <section className="space-y-3">
              <p className="text-caption leading-relaxed text-muted">
                汇总执行单元工作量与采集诊断；可切换时间范围与领域范围，展开异常可查看失败运行。正常调用明细与工具函数名不展示。
              </p>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <h3 className="text-body font-bold text-primary">
                    执行单元工作量（近 {days} 天）
                  </h3>
                  {executionUsage.data ? (
                    <span className="text-caption text-muted">
                      共 {executionUsage.data.total_runs} 次运行
                      {executionUsage.data.total_tokens !== null
                        ? ` · ${formatTokenCount(
                            executionUsage.data.total_tokens,
                          )} tokens`
                        : ""}
                      {executionUsage.data.usage_missing_runs > 0
                        ? ` · ${executionUsage.data.usage_missing_runs} 次缺少用量`
                        : ""}
                    </span>
                  ) : null}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={days}
                    onChange={(event) =>
                      setDays(Number(event.target.value))
                    }
                    aria-label="筛选时间范围"
                    className="rounded-control border border-[var(--border-default)] bg-surface px-3 py-1.5 text-caption font-medium text-primary"
                  >
                    <option value={7}>近 7 天</option>
                    <option value={30}>近 30 天</option>
                    <option value={90}>近 90 天</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => {
                      void executionUsage.refetch();
                      void ingestion.refetch();
                    }}
                    className="rounded-control border border-[var(--border-default)] bg-surface px-3 py-1.5 text-caption font-semibold text-secondary transition-colors hover:bg-subtle hover:text-primary"
                  >
                    刷新数据
                  </button>
                </div>
              </div>
              <ExecutionUsageSection
                data={executionUsage.data}
                days={days}
                loading={executionUsage.isLoading}
                error={executionUsage.isError}
              />
            </section>
    
          <section className="space-y-4 border-t border-[var(--border-default)] pt-6">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h3 className="text-body font-bold text-primary">
                  采集诊断
                </h3>
                <p className="mt-1 text-caption leading-relaxed text-muted">
                  只展示需要处理的异常；正常信源与成功任务已隐藏。错误信息已截断。
                </p>
              </div>
              <label className="flex items-center gap-2 text-caption font-medium text-secondary">
                范围
                <select
                  value={domainId ?? ""}
                  onChange={(event) =>
                    setDomainId(event.target.value || null)
                  }
                  className="rounded-control border border-[var(--border-default)] bg-surface px-3 py-1.5 text-caption font-medium text-primary"
                >
                  <option value="">全部领域</option>
                  {domains.map((domain) => (
                    <option key={domain.id} value={domain.id}>
                      {domain.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
    
            {ingestion.isLoading ? (
              <p className="text-caption text-muted">
                正在加载采集状态…
              </p>
            ) : ingestion.isError ? (
              <p className="text-caption text-danger">
                采集状态加载失败，请稍后重试。
              </p>
            ) : !status?.found ? (
              <p className="text-caption text-muted">
                {status?.note || "未找到目标领域的采集状态。"}
              </p>
            ) : (
              <>
                {issueCards.length > 0 ? (
                  <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
                    {issueCards.map((card) => (
                      <MetricCard
                        key={card.key}
                        label={card.label}
                        value={card.value}
                        tone={card.tone}
                      />
                    ))}
                  </div>
                ) : null}
    
                <p className="text-caption leading-relaxed text-muted">
                  {healthySourceContext}
                </p>
    
                {retryingSources > 0 ? (
                  <p className="text-caption leading-relaxed text-secondary">
                    另有 {retryingSources} 个信源抓取失败，正在自动重试，暂无需人工处理。
                  </p>
                ) : null}
    
                {retryingProcessing > 0 ? (
                  <p className="text-caption leading-relaxed text-secondary">
                    另有 {retryingProcessing} 条失败处理正在自动重试，暂无需人工处理。
                  </p>
                ) : null}
    
                {!hasManualIssues ? (
                  <p className="text-caption leading-relaxed text-muted">
                    {noIngestionData
                      ? "当前范围内没有采集信源或处理记录。"
                      : retryingSources > 0 || retryingProcessing > 0
                        ? "当前没有需要人工处理的异常。正常信源与成功任务已隐藏。"
                        : "当前采集与处理无异常。正常信源与成功任务已隐藏。"}
                  </p>
                ) : null}
    
                {status.sources.length > 0 ? (
                  <div className="space-y-2">
                    <h4 className="text-caption font-semibold text-secondary">
                      需关注的信源 ·{" "}
                      {status.scope.domain_name || "全部领域"}
                    </h4>
                    <div
                      className="atlas-staging-group divide-y divide-[var(--border-default)]/70"
                      style={FLAT_PANEL_STYLE}
                    >
                      {status.sources.map((source) => (
                        <div
                          key={source.source_id}
                          className="atlas-staging-row px-4 py-3 text-caption"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <div className="truncate font-semibold text-primary">
                                {source.name || source.source_id}
                              </div>
                              <p
                                className={`mt-0.5 leading-relaxed ${
                                  source.issue_severity
                                    ? INGESTION_ISSUE_TONE[
                                        source.issue_severity
                                      ]
                                    : "text-secondary"
                                }`}
                              >
                                {source.issue_message || "需要关注。"}
                              </p>
                            </div>
                            <span
                              className={`shrink-0 font-semibold ${
                                source.issue_severity
                                  ? INGESTION_ISSUE_TONE[
                                      source.issue_severity
                                    ]
                                  : "text-secondary"
                              }`}
                            >
                              {ingestionIssueLabel(source)}
                            </span>
                          </div>
                          <div className="mt-1 text-muted">
                            {source.consecutive_failures > 0
                              ? `连续失败 ${source.consecutive_failures} 次 · `
                              : ""}
                            {source.consecutive_empty_fetches > 0
                              ? `连续空结果 ${source.consecutive_empty_fetches} 次 · `
                              : ""}
                            最近尝试{" "}
                            {source.last_attempt_at
                              ? formatTime(source.last_attempt_at)
                              : "从未"}
                            {source.last_failed_job_at
                              ? ` · 最近失败任务 ${formatTime(source.last_failed_job_at)}`
                              : ""}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
                {status.issues_truncated ? (
                  <p className="text-caption text-muted">
                    仅显示前 {status.sources.length} 个异常信源，请缩小领域范围查看。
                  </p>
                ) : null}
    
                {exhaustedRows.length > 0 ? (
                  <div className="space-y-2">
                    <h4 className="text-caption font-semibold text-secondary">
                      失败处理（已耗尽）
                    </h4>
                    <div
                      className="atlas-staging-group divide-y divide-[var(--border-default)]/70"
                      style={FLAT_PANEL_STYLE}
                    >
                      {exhaustedRows.map((item) => (
                        <div
                          key={`${item.domain_id}-${item.source_id}`}
                          className="atlas-staging-row px-4 py-3 text-caption"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-primary">
                              {item.domain_name} ·{" "}
                              {item.source_title || item.source_id}
                            </span>
                            <span className="text-muted">
                              尝试 {item.attempts} 次
                            </span>
                          </div>
                          <p className="mt-0.5 text-danger">
                            {item.last_error || "未记录错误原因。"}
                          </p>
                        </div>
                      ))}
                    </div>
                    {status.failed_processing_truncated ? (
                      <p className="text-caption text-muted">
                        仅列出最近 {exhaustedRows.length} 条，共{" "}
                        {status.summary.exhausted_processing_count} 条已耗尽。
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </>
            )}
          </section>
          </div>
        ) : (
          <ContentChangesSection
            domains={domains}
            initialDomainId={requestedTab?.domainId ?? null}
            requestKey={requestedTab?.nonce ?? 0}
          />
        )}
      </div>
    </div>
  );
}
