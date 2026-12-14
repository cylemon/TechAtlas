import { useEffect, useState, type CSSProperties } from "react";

import { useToast } from "../../components/Toast";
import type {
  DomainRefreshResult,
  DomainUpdateInput,
  SeedDomain,
} from "../../lib/types";
import { SourceCoveragePanel } from "../sources/SourceCoveragePanel";
import { CandidatePool } from "./CandidatePool";
import { DomainEditModal } from "./DomainEditModal";
import { KnowledgeCandidates } from "./KnowledgeCandidates";
import {
  useDeleteDomain,
  useDomains,
  useRefreshDomain,
  useReviewDomainSources,
  useUpdateDomain,
} from "./queries";

const inputClass =
  "w-full rounded-control bg-subtle px-3 py-2 text-body text-primary placeholder:text-muted disabled:cursor-not-allowed disabled:text-muted";
const DELETE_CONFIRM_ENTITY_THRESHOLD = 50;
const DOMAIN_TAB_KEY = "techatlas.domain.tab";
const KNOWLEDGE_DOMAIN_KEY = "techatlas.domain.knowledgeDomainId";

type DomainTab = "seeds" | "knowledge" | "pool";

function readStoredDomainTab(): DomainTab {
  try {
    const stored = window.localStorage.getItem(DOMAIN_TAB_KEY);
    if (
      stored === "seeds" ||
      stored === "knowledge" ||
      stored === "pool"
    ) {
      return stored;
    }
  } catch {
    // Ignore storage failures and use the default tab.
  }
  return "seeds";
}

function readStoredKnowledgeDomainId(): string | null {
  try {
    return window.localStorage.getItem(KNOWLEDGE_DOMAIN_KEY);
  } catch {
    return null;
  }
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function DeleteDomainModal({
  domain,
  busy,
  onClose,
  onConfirm,
  onDeactivate,
}: {
  domain: SeedDomain;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
  onDeactivate: () => void;
}) {
  const [confirmName, setConfirmName] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const requiresName =
    domain.entity_count >= DELETE_CONFIRM_ENTITY_THRESHOLD;

  const close = () => {
    if (!busy) onClose();
  };

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [busy, onClose]);

  const submit = () => {
    if (requiresName && confirmName.trim() !== domain.name) {
      setLocalError("请输入完整领域名称以确认删除。");
      return;
    }
    setLocalError(null);
    onConfirm();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--overlay-scrim)] p-4 backdrop-blur-sm"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-domain-title"
        className="max-h-[calc(100vh-32px)] w-full max-w-md overflow-y-auto rounded-panel bg-surface p-5 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 border-b border-[var(--bg-subtle)] pb-3">
          <h2
            id="delete-domain-title"
            className="text-title font-bold text-primary"
          >
            删除领域：{domain.name}
          </h2>
          <button
            type="button"
            onClick={close}
            disabled={busy}
            aria-label="关闭"
            className="text-muted transition-colors hover:text-primary disabled:cursor-not-allowed"
          >
            ✕
          </button>
        </div>

        <p className="mt-3 text-body leading-relaxed text-secondary">
          将永久删除该领域的
          <b className="font-mono text-primary"> {domain.entity_count} </b>
          个实体、
          <b className="font-mono text-primary"> {domain.relation_count} </b>
          条关系与
          <b className="font-mono text-primary"> {domain.briefing_count} </b>
          期简报，并解除
          <b className="font-mono text-primary"> {domain.channel_count} </b>
          个信源订阅。共享信源和原始证据不会删除，Atlas 聊天记录保留。
        </p>

        <p className="mt-3 text-caption text-danger">
          此操作不可撤销。若只想停止更新并保留图谱，请使用“停用”。
        </p>

        {requiresName ? (
          <div className="mt-3">
            <label className="mb-1 block text-caption text-muted">
              输入领域名称“{domain.name}”以确认删除
            </label>
            <input
              type="text"
              value={confirmName}
              autoFocus
              disabled={busy}
              onChange={(event) => {
                setConfirmName(event.target.value);
                setLocalError(null);
              }}
              placeholder={domain.name}
              className={inputClass}
            />
          </div>
        ) : null}

        {localError ? (
          <p className="mt-2 text-caption text-danger">{localError}</p>
        ) : null}

        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <button
            type="button"
            onClick={close}
            disabled={busy}
            className="rounded-control bg-subtle px-3 py-1.5 text-body text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
          >
            取消
          </button>
          {domain.is_active ? (
            <button
              type="button"
              onClick={onDeactivate}
              disabled={busy}
              className="rounded-control bg-subtle px-3 py-1.5 text-body font-medium text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
            >
              改为停用（保留图谱）
            </button>
          ) : null}
          <button
            type="button"
            onClick={submit}
            disabled={busy}
            className={`rounded-control px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)] transition-colors ${busy
                ? "cursor-not-allowed bg-[var(--text-muted)]"
                : "bg-[var(--status-danger)]"
              }`}
          >
            {busy ? "删除中…" : "永久删除"}
          </button>
        </div>
      </div>
    </div>
  );
}

function refreshStageLabel(domain: SeedDomain): string {
  const job = domain.refresh_job;
  if (!job) return "采集并分析";
  if (job.status === "FAILED") return "重试采集并分析";
  if (job.status !== "PENDING" && job.status !== "RUNNING") {
    return "采集并分析";
  }
  const stage = job.progress?.stage;
  if (stage === "FETCHING") return "采集中…";
  if (stage === "ANALYZING") return "分析中…";
  return "处理中…";
}

function refreshFailureSummary(
  result: DomainRefreshResult,
): string | null {
  const parts: string[] = [];
  if ((result.analysis_failed ?? 0) > 0) {
    parts.push(`${result.analysis_failed} 条内容分析失败`);
  }
  if ((result.sources_failed ?? 0) > 0) {
    parts.push(`${result.sources_failed} 个信源抓取失败`);
  }
  return parts.length > 0 ? parts.join("；") : null;
}

function DomainCard({
  domain,
  busy,
  refreshing,
  onToggle,
  onRefresh,
  onReviewPending,
  onEdit,
  onDelete,
  onOpenSettings,
  supplementing,
  onSupplement,
}: {
  domain: SeedDomain;
  busy: boolean;
  refreshing: boolean;
  onToggle: () => void;
  onRefresh: () => void;
  onReviewPending: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onOpenSettings?: () => void;
  supplementing?: boolean;
  onSupplement?: () => void;
}) {
  const activeChannelCount = domain.channels.filter(
    (channel) => channel.status === "ACTIVE",
  ).length;
  const profileJob = domain.profile_job;
  const profileActive =
    profileJob?.status === "PENDING" ||
    profileJob?.status === "RUNNING";
  const profileFailed = profileJob?.status === "FAILED";
  const profileGenerated = profileJob?.status === "COMPLETED";
  const refreshJob = domain.refresh_job;
  const refreshActive =
    refreshJob?.status === "PENDING" ||
    refreshJob?.status === "RUNNING";
  const refreshFailed = refreshJob?.status === "FAILED";
  const refreshCompleted = refreshJob?.status === "COMPLETED";
  const refreshResult = refreshJob?.result ?? null;
  const refreshIssue = refreshResult
    ? refreshFailureSummary(refreshResult)
    : null;
  const refreshFailure = refreshResult?.failure_messages?.[0] ?? null;
  const pendingTotal =
    domain.pending_admission_entity_count +
    domain.pending_admission_relation_count;
  const refreshDisabled =
    busy ||
    refreshing ||
    refreshActive ||
    !domain.is_active ||
    activeChannelCount === 0;
  const refreshDisabledReason = !domain.is_active
    ? "领域已停用，启用后才能采集并分析。"
    : activeChannelCount === 0
      ? "先为领域订阅至少一个已启用的信源。"
      : undefined;
  const refreshDetail = [
    refreshJob?.error_message,
    ...(refreshJob?.result?.failure_messages ?? []),
  ]
    .filter((item): item is string => Boolean(item))
    .join("\n");

  const accentColor = domain.is_active
    ? refreshFailed
      ? "var(--status-danger)"
      : "var(--status-verified)"
    : "var(--border-default)";

  return (
    <article
      className={`atlas-card atlas-candidate-card flex h-full flex-col gap-3.5 p-5 pl-6 ${domain.is_active ? "" : "opacity-80"}`}
      style={{ "--candidate-accent": accentColor } as CSSProperties}
    >
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-title font-bold tracking-tight text-primary">
              {domain.name}
            </h3>
            {!profileActive && profileGenerated ? (
              <span className="text-caption font-medium text-muted">
                AI 画像
              </span>
            ) : null}
          </div>
        </div>
        <span
          className={`flex shrink-0 items-center gap-1.5 text-caption font-semibold ${domain.is_active ? "text-verified" : "text-muted"}`}
        >
          <span
            className={`atlas-status-dot ${domain.is_active ? "atlas-live-dot" : ""}`}
            aria-hidden="true"
          />
          <span>{domain.is_active ? "ACTIVE" : "PAUSED"}</span>
        </span>
      </header>

      <div className="space-y-1.5">
        <p className="line-clamp-3 text-body leading-relaxed text-secondary">
          {domain.description || (
            <span className="text-muted">
              {profileActive
                ? "Atlas 正在根据领域名称与订阅信源生成研究画像…"
                : "领域画像尚未生成。"}
            </span>
          )}
        </p>
        {profileActive && domain.description ? (
          <p className="text-caption text-brand">
            Atlas 正在更新研究画像…
          </p>
        ) : null}
        {profileFailed ? (
          <div className="flex flex-wrap items-center gap-2 text-caption text-danger">
            <span
              className="line-clamp-1"
              title={profileJob?.error_message ?? ""}
            >
              {profileJob?.error_message || "存量领域画像生成失败。"}
            </span>
            {onOpenSettings ? (
              <button
                type="button"
                onClick={onOpenSettings}
                className="shrink-0 font-medium text-brand hover:underline"
              >
                检查模型配置
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      <SourceCoveragePanel
        domain={domain}
        supplementing={supplementing}
        onSupplement={onSupplement}
      />

      {refreshActive ? (
        <div className="atlas-flat-inset flex items-center gap-2 border border-[color-mix(in_srgb,var(--color-brand)_30%,transparent)] bg-[color-mix(in_srgb,var(--color-brand)_5%,transparent)] px-3 py-2 text-caption text-brand">
          <span
            className="atlas-status-dot atlas-live-dot"
            aria-hidden="true"
          />
          <span className="truncate">
            {refreshJob?.progress?.message ||
              "正在采集并分析领域信源…"}
          </span>
        </div>
      ) : refreshFailed ? (
        <p
          className="atlas-flat-inset line-clamp-2 border border-[color-mix(in_srgb,var(--status-danger)_30%,transparent)] bg-[color-mix(in_srgb,var(--status-danger)_5%,transparent)] px-3 py-2 text-caption text-danger"
          title={refreshDetail || undefined}
        >
          {refreshJob?.error_message || "采集并分析失败，可重试。"}
        </p>
      ) : refreshCompleted && (refreshIssue || refreshFailure) ? (
        <div className="atlas-flat-inset border border-[color-mix(in_srgb,var(--status-danger)_25%,transparent)] bg-[color-mix(in_srgb,var(--status-danger)_5%,transparent)] px-3 py-2 text-caption text-danger">
          {refreshIssue ? (
            <p title={refreshDetail || undefined}>上次采集：{refreshIssue}</p>
          ) : null}
          {refreshFailure ? (
            <p className="line-clamp-1 opacity-85" title={refreshDetail}>
              {refreshFailure}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="mt-auto space-y-3">
        <div className="atlas-flat-inset grid grid-cols-3 divide-x divide-[var(--border-default)] border border-[var(--border-default)] py-2.5 text-center">
          <div className="px-2">
            <div className="font-mono text-body font-bold text-primary">
              {domain.entity_count}
            </div>
            <div className="text-caption text-muted">图谱实体</div>
          </div>
          <div className="px-2">
            <div className="font-mono text-body font-bold text-primary">
              {domain.channel_count}
            </div>
            <div className="text-caption text-muted">订阅信源</div>
          </div>
          <div className="px-2">
            {pendingTotal > 0 ? (
              <button
                type="button"
                onClick={onReviewPending}
                className="group w-full"
              >
                <div className="font-mono text-body font-bold text-brand group-hover:underline">
                  {pendingTotal}
                </div>
                <div className="text-caption font-medium text-brand">
                  待审知识 →
                </div>
              </button>
            ) : (
              <div>
                <div className="font-mono text-body font-bold text-muted">
                  0
                </div>
                <div className="text-caption text-muted">待审知识</div>
              </div>
            )}
          </div>
        </div>

        {!refreshActive && domain.pending_processing_count > 0 ? (
          <p className="text-caption text-muted">
            还有{" "}
            <span className="font-mono font-semibold text-secondary">
              {domain.pending_processing_count}
            </span>{" "}
            条内容待分析，可再次采集。
          </p>
        ) : null}

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-[color-mix(in_srgb,var(--border-default)_70%,transparent)] pt-3">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onEdit}
              disabled={busy}
              className={`rounded-control px-2 py-1 text-caption font-medium transition-colors hover:bg-subtle ${busy
                  ? "cursor-not-allowed text-muted"
                  : "text-secondary hover:text-primary"
                }`}
            >
              编辑
            </button>
            <button
              type="button"
              onClick={onToggle}
              disabled={busy}
              className={`rounded-control px-2 py-1 text-caption font-medium transition-colors hover:bg-subtle ${busy
                  ? "cursor-not-allowed text-muted"
                  : domain.is_active
                    ? "text-muted hover:text-review"
                    : "text-verified"
                }`}
            >
              {domain.is_active ? "停用" : "启用"}
            </button>
            <button
              type="button"
              onClick={onDelete}
              disabled={busy}
              title="删除领域并清理该领域图谱"
              className={`rounded-control px-2 py-1 text-caption font-medium transition-colors hover:bg-subtle ${busy
                  ? "cursor-not-allowed text-muted"
                  : "text-muted hover:text-danger"
                }`}
            >
              删除
            </button>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshDisabled}
            title={refreshDisabledReason}
            className={`rounded-control px-3 py-1 text-caption font-semibold transition-colors ${refreshDisabled
                ? "cursor-not-allowed border border-[var(--border-default)] bg-subtle text-muted"
                : refreshFailed
                  ? "border border-[color-mix(in_srgb,var(--status-danger)_40%,transparent)] bg-[color-mix(in_srgb,var(--status-danger)_10%,transparent)] text-danger hover:bg-[color-mix(in_srgb,var(--status-danger)_15%,transparent)]"
                  : "border border-[color-mix(in_srgb,var(--color-brand)_35%,transparent)] bg-[color-mix(in_srgb,var(--color-brand)_10%,transparent)] text-brand hover:bg-[color-mix(in_srgb,var(--color-brand)_15%,transparent)]"
              }`}
          >
            {refreshing ? "提交中…" : refreshStageLabel(domain)}
          </button>
        </footer>
      </div>
    </article>
  );
}

export function DomainEvolutionPage({
  onOpenSettings,
  onActiveDomainChange,
  requestedTab = null,
}: {
  onOpenSettings?: () => void;
  onActiveDomainChange?: (domain: {
    id: string;
    name: string;
  } | null) => void;
  requestedTab?: {
    tab: "knowledge" | "pool";
    nonce: number;
  } | null;
}) {
  const domainsQuery = useDomains();
  const updateDomain = useUpdateDomain();
  const deleteDomain = useDeleteDomain();
  const refreshDomain = useRefreshDomain();
  const reviewDomainSources = useReviewDomainSources();
  const { showToast } = useToast();

  const [tab, setTab] = useState<DomainTab>(readStoredDomainTab);
  const [knowledgeDomainId, setKnowledgeDomainId] = useState<
    string | null
  >(readStoredKnowledgeDomainId);

  useEffect(() => {
    if (!requestedTab) return;
    setTab(requestedTab.tab);
    if (requestedTab.tab === "knowledge") {
      setKnowledgeDomainId(null);
    }
  }, [requestedTab?.nonce]);

  useEffect(() => {
    try {
      window.localStorage.setItem(DOMAIN_TAB_KEY, tab);
    } catch {
      // Persisting the active tab is best effort.
    }
  }, [tab]);

  useEffect(() => {
    try {
      if (knowledgeDomainId) {
        window.localStorage.setItem(
          KNOWLEDGE_DOMAIN_KEY,
          knowledgeDomainId,
        );
      } else {
        window.localStorage.removeItem(KNOWLEDGE_DOMAIN_KEY);
      }
    } catch {
      // Persisting the knowledge domain is best effort.
    }
  }, [knowledgeDomainId]);
  const [pendingDelete, setPendingDelete] = useState<SeedDomain | null>(
    null,
  );
  const [editingDomain, setEditingDomain] =
    useState<SeedDomain | null>(null);

  const domains = domainsQuery.data?.items ?? [];
  const busy = updateDomain.isPending || deleteDomain.isPending;
  const activeKnowledgeDomain =
    domains.find((item) => item.id === knowledgeDomainId) ?? null;

  useEffect(() => {
    onActiveDomainChange?.(
      tab === "knowledge" && activeKnowledgeDomain
        ? {
            id: activeKnowledgeDomain.id,
            name: activeKnowledgeDomain.name,
          }
        : null,
    );
  }, [
    tab,
    activeKnowledgeDomain?.id,
    activeKnowledgeDomain?.name,
    onActiveDomainChange,
  ]);

  useEffect(() => {
    if (!knowledgeDomainId || !domainsQuery.data) return;
    if (
      !domainsQuery.data.items.some(
        (item) => item.id === knowledgeDomainId,
      )
    ) {
      setKnowledgeDomainId(null);
    }
  }, [domainsQuery.data, knowledgeDomainId]);

  const handleToggle = async (domain: SeedDomain) => {
    try {
      await updateDomain.mutateAsync({
        domainId: domain.id,
        patch: { is_active: !domain.is_active },
      });
      if (domain.is_active) {
        showToast(
          `领域【${domain.name}】已停用：后续不再抓取或抽取，已排队的处理任务会被跳过；已有图谱保留只读。`,
          "info",
        );
      } else {
        showToast(
          `领域【${domain.name}】已启用，仅处理启用后新出现的内容，不补跑停用期间的积压。`,
          "success",
        );
      }
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleDelete = (domain: SeedDomain) => {
    setPendingDelete(domain);
  };

  const confirmDelete = async () => {
    const domain = pendingDelete;
    if (!domain) return;
    try {
      const result = await deleteDomain.mutateAsync(domain.id);
      setPendingDelete(null);
      const summary = [`已删除领域【${domain.name}】`];
      if (result.deleted_entity_count > 0) {
        summary.push(`${result.deleted_entity_count} 个实体`);
      }
      if (result.deleted_relation_count > 0) {
        summary.push(`${result.deleted_relation_count} 条关系`);
      }
      if (result.deleted_briefing_count > 0) {
        summary.push(`${result.deleted_briefing_count} 期简报`);
      }
      if (result.cancelled_job_count > 0) {
        summary.push(`取消 ${result.cancelled_job_count} 个任务`);
      }
      if (result.cancelled_action_count > 0) {
        summary.push(
          `取消 ${result.cancelled_action_count} 个待确认动作`,
        );
      }
      showToast(
        `${summary.join("，")}；共享信源与原始证据已保留。`,
        "success",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const deactivateInstead = () => {
    const domain = pendingDelete;
    if (!domain) return;
    setPendingDelete(null);
    void handleToggle(domain);
  };

  const handleRefresh = async (domain: SeedDomain) => {
    try {
      await refreshDomain.mutateAsync(domain.id);
      showToast(
        `已开始采集并分析【${domain.name}】的信源，完成后请在“候选知识”确认新增节点。`,
        "info",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleSupplementSources = async (domain: SeedDomain) => {
    try {
      await reviewDomainSources.mutateAsync(domain.id);
      showToast(
        `已开始为【${domain.name}】补充缺失类别的信源，完成后覆盖矩阵会自动刷新。`,
        "info",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleReviewPending = (domain: SeedDomain) => {
    setKnowledgeDomainId(domain.id);
    setTab("knowledge");
  };

  const handleEditSave = async (patch: DomainUpdateInput) => {
    if (!editingDomain) return;
    try {
      await updateDomain.mutateAsync({
        domainId: editingDomain.id,
        patch,
      });
      showToast("领域已更新", "success");
      setEditingDomain(null);
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  return (
    <div className="flex h-full flex-col bg-canvas">
      <div className="mx-auto flex w-full max-w-[1440px] items-center gap-4 px-6 py-3.5">
        <div className="flex min-w-0 flex-1 items-center gap-6 overflow-x-auto">
          <button
            type="button"
            onClick={() => setTab("seeds")}
            className={`shrink-0 border-b-2 py-2 text-body transition-colors ${tab === "seeds"
                ? "border-[var(--color-brand)] font-bold text-brand"
                : "border-transparent font-medium text-secondary hover:text-primary"
              }`}
          >
            种子领域
          </button>
          <button
            type="button"
            onClick={() => setTab("knowledge")}
            className={`shrink-0 border-b-2 py-2 text-body transition-colors ${tab === "knowledge"
                ? "border-[var(--color-brand)] font-bold text-brand"
                : "border-transparent font-medium text-secondary hover:text-primary"
              }`}
          >
            候选知识
          </button>
          <button
            type="button"
            onClick={() => setTab("pool")}
            className={`shrink-0 border-b-2 py-2 text-body transition-colors ${tab === "pool"
                ? "border-[var(--color-brand)] font-bold text-brand"
                : "border-transparent font-medium text-secondary hover:text-primary"
              }`}
          >
            候选领域
          </button>
        </div>
        {tab === "seeds" && domains.length > 0 ? (
          <span className="shrink-0 text-right font-mono text-caption text-muted">
            共 {domains.length} 个领域 ·{" "}
            {domains.filter((domain) => domain.is_active).length} 活跃
          </span>
        ) : null}
      </div>

      <div className="mx-auto w-full max-w-[1440px] flex-1 overflow-y-auto px-6 pb-10">
        {tab === "pool" ? (
          <CandidatePool
            onOpenDomain={() => setTab("seeds")}
            onOpenSettings={onOpenSettings}
          />
        ) : tab === "knowledge" ? (
          <KnowledgeCandidates
            domains={domains}
            domainId={knowledgeDomainId}
            onDomainChange={setKnowledgeDomainId}
          />
        ) : (
          <div className="space-y-4">
            <p className="text-caption leading-relaxed text-muted">
              确认创建的领域在这里统一管理：可查看领域画像、信源覆盖与图谱规模；对单个领域采集并分析、补充缺失类别，或编辑、停用、删除。
            </p>
            {domainsQuery.isLoading ? (
              <p className="py-8 text-body text-secondary">
                正在加载关注领域…
              </p>
            ) : domainsQuery.isError || !domainsQuery.data ? (
              <div className="space-y-2 py-8">
                <p className="text-body text-danger">
                  {domainsQuery.error instanceof Error
                    ? domainsQuery.error.message
                    : "加载关注领域失败。"}
                </p>
                <button
                  type="button"
                  onClick={() => void domainsQuery.refetch()}
                  className="text-body font-medium text-brand hover:underline"
                >
                  重试
                </button>
              </div>
            ) : domains.length === 0 ? (
              <div className="rounded-panel bg-surface p-6">
                <p className="text-body font-semibold text-primary">
                  尚未创建关注领域
                </p>
                <p className="mt-1 text-caption leading-relaxed text-muted">
                  双击 Atlas 悬浮球，描述你想持续追踪的方向。Atlas 会创建候选卡，你在候选领域确认后才会创建领域。
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3">
                {domains.map((domain) => (
                  <DomainCard
                    key={domain.id}
                    domain={domain}
                    busy={busy}
                    refreshing={
                      refreshDomain.isPending &&
                      refreshDomain.variables === domain.id
                    }
                    onToggle={() => void handleToggle(domain)}
                    onRefresh={() => void handleRefresh(domain)}
                    onReviewPending={() => handleReviewPending(domain)}
                    onEdit={() => setEditingDomain(domain)}
                    onDelete={() => void handleDelete(domain)}
                    onOpenSettings={onOpenSettings}
                    supplementing={
                      reviewDomainSources.isPending &&
                      reviewDomainSources.variables === domain.id
                    }
                    onSupplement={() =>
                      void handleSupplementSources(domain)
                    }
                  />
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {pendingDelete ? (
        <DeleteDomainModal
          key={pendingDelete.id}
          domain={pendingDelete}
          busy={busy}
          onClose={() => setPendingDelete(null)}
          onConfirm={() => void confirmDelete()}
          onDeactivate={deactivateInstead}
        />
      ) : null}

      {editingDomain ? (
        <DomainEditModal
          key={editingDomain.id}
          domain={editingDomain}
          busy={updateDomain.isPending}
          onClose={() => setEditingDomain(null)}
          onSave={handleEditSave}
        />
      ) : null}
    </div>
  );
}
