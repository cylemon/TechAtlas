import {
  useEffect,
  useMemo,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { useToast } from "../../components/Toast";
import type {
  CandidatePatchInput,
  DomainCandidate,
} from "../../lib/types";
import { useDataSources } from "../sources/queries";
import { formatSourceTime } from "../sources/sourceFormat";
import { CandidateEditorModal } from "./CandidateEditorModal";
import {
  useCandidates,
  useDeleteCandidate,
  usePatchCandidate,
  usePromoteCandidateCard,
  useRejudgeCandidate,
} from "./queries";

const PLAN_STATUS_LABELS: Record<string, string> = {
  NOT_REQUESTED: "信源准备中",
  PENDING: "信源准备中",
  DISCOVERING: "信源发现中",
  READY: "信源已就绪",
  NO_MATCH: "暂无匹配信源",
  FAILED: "信源生成失败",
  STALE: "信源需更新",
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" || parsed.protocol === "https:"
      ? value
      : null;
  } catch {
    return null;
  }
}

function sourceTime(source: {
  published_at: string | null;
  fetched_at: string | null;
}): string {
  if (source.published_at) {
    return formatSourceTime(source.published_at);
  }
  if (source.fetched_at) {
    return `抓取于 ${formatSourceTime(source.fetched_at)}`;
  }
  return "时间未知";
}

function blockingErrors(candidate: DomainCandidate): string[] {
  const validation = candidate.validation;
  return [
    ...(validation.hard_errors ?? []),
    ...(validation.charter_errors ?? []),
    ...(validation.admission_errors ?? []),
  ].filter((item, index, items) => items.indexOf(item) === index);
}

function canConfirm(candidate: DomainCandidate): boolean {
  return (
    candidate.status === "PENDING_CONFIRMATION" &&
    !candidate.rejudging &&
    candidate.judgment_status === "ACCEPTED" &&
    candidate.validation.ready !== false &&
    blockingErrors(candidate).length === 0
  );
}

function canRejudge(candidate: DomainCandidate): boolean {
  if (
    candidate.status !== "PENDING_CONFIRMATION" ||
    candidate.rejudging ||
    candidate.judgment_status === "JUDGING"
  ) {
    return false;
  }
  return candidate.judgment_status !== "ACCEPTED";
}

function statusLabel(candidate: DomainCandidate): string {
  if (candidate.status === "PROMOTED") return "已创建";
  if (candidate.rejudging) return "重新判断中";
  if (candidate.judgment_status === "JUDGING") return "判断中";
  if (candidate.judgment_status === "NEEDS_FIX") {
    return "待修正";
  }
  if (candidate.judgment_status === "FAILED") {
    return "判断失败";
  }
  if (candidate.judgment_status === "REJECTED") {
    return "判断未通过";
  }
  if (!candidate.judgment_status) return "等待判断";
  return "待确认";
}

function statusTone(candidate: DomainCandidate): string {
  if (candidate.rejudging || candidate.judgment_status === "JUDGING") {
    return "text-brand";
  }
  if (candidate.judgment_status === "ACCEPTED") {
    return "text-verified";
  }
  if (candidate.judgment_status === "NEEDS_FIX") {
    return "text-review";
  }
  if (
    candidate.judgment_status === "FAILED" ||
    candidate.judgment_status === "REJECTED"
  ) {
    return "text-danger";
  }
  return "text-secondary";
}

function planStatusLabel(candidate: DomainCandidate): string | null {
  const status = candidate.source_plan_status;
  if (!status) return null;
  return PLAN_STATUS_LABELS[status] ?? status;
}

function candidateAccent(candidate: DomainCandidate): string {
  if (candidate.status === "PROMOTED") return "var(--border-default)";
  if (candidate.rejudging || candidate.judgment_status === "JUDGING") {
    return "var(--color-brand)";
  }
  if (candidate.judgment_status === "ACCEPTED") {
    return "var(--status-verified)";
  }
  if (candidate.judgment_status === "NEEDS_FIX") {
    return "var(--status-review)";
  }
  if (
    candidate.judgment_status === "FAILED" ||
    candidate.judgment_status === "REJECTED"
  ) {
    return "var(--status-danger)";
  }
  return "var(--border-default)";
}

function CandidateCard({
  candidate,
  busy,
  onView,
  onRejudge,
  onPromote,
  onDelete,
}: {
  candidate: DomainCandidate;
  busy: boolean;
  onView: () => void;
  onRejudge: () => void;
  onPromote: () => void;
  onDelete: () => void;
}) {
  const planLabel = planStatusLabel(candidate);
  const confirmable = canConfirm(candidate);
  const rejudgeable = canRejudge(candidate);
  const reasons = candidate.judgment?.reasons ?? [];
  const firstEvidence =
    candidate.scout_evidence_quotes[0]?.quote ?? null;
  const hasScoutJudgment = Boolean(
    candidate.cross_domain_scenario ||
      candidate.scout_rationale ||
      firstEvidence,
  );
  const originLabel = candidate.origin_domains
    .map(
      (origin) =>
        `${origin.domain_name}${origin.is_deleted ? "（已删除）" : ""}`,
    )
    .join(" / ");
  const accent = candidateAccent(candidate);

  return (
    <article
      className="atlas-candidate-card flex h-full flex-col gap-3.5 p-5 pl-6"
      style={{ "--candidate-accent": accent } as CSSProperties}
    >
      <header className="space-y-1.5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="min-w-0 flex-1 text-title font-bold tracking-tight text-primary">
            {candidate.candidate_name}
          </h3>
          <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 pt-0.5">
            <span
              className={`inline-flex items-center gap-1.5 text-caption font-semibold ${statusTone(candidate)}`}
            >
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-pill bg-current"
                aria-hidden="true"
              />
              <span>{statusLabel(candidate)}</span>
            </span>
            {planLabel ? (
              <span className="text-caption font-semibold text-muted">
                {planLabel}
              </span>
            ) : null}
            {candidate.duplicate_hints.length > 0 ? (
              <span className="text-caption font-semibold text-review">
                疑似重复 {candidate.duplicate_hints.length}
              </span>
            ) : null}
          </div>
        </div>
        {originLabel ? (
          <div className="flex items-center gap-1.5 text-caption text-muted">
            <span
              className="inline-block h-1 w-1 rounded-pill bg-[var(--text-muted)]"
              aria-hidden="true"
            />
            <span className="truncate">种子领域：{originLabel}</span>
          </div>
        ) : null}
      </header>

      {reasons.length > 0 ? (
        <p className="line-clamp-3 text-caption leading-relaxed text-review">
          {reasons[0]}
          {reasons.length > 1
            ? `（共 ${reasons.length} 条原因，详见“查看”）`
            : ""}
        </p>
      ) : null}

      {hasScoutJudgment ? (
        <div className="space-y-2.5">
          {candidate.cross_domain_scenario ? (
            <div>
              <div className="text-caption font-semibold tracking-wide text-muted">
                领域侦察判断
              </div>
              <p className="mt-1 text-body leading-relaxed text-secondary">
                {candidate.cross_domain_scenario}
              </p>
            </div>
          ) : null}
          {firstEvidence ? (
            <div className="atlas-quote-block">
              <div className="text-caption font-semibold text-muted">
                原文依据（逐字）
              </div>
              <p className="mt-1 line-clamp-4 font-serif text-caption leading-relaxed text-secondary">
                {firstEvidence}
              </p>
            </div>
          ) : candidate.scout_rationale ? (
            <p className="rounded-chip border border-dashed border-[var(--border-default)] bg-[color-mix(in_srgb,var(--bg-canvas)_60%,transparent)] px-3 py-2 text-caption leading-relaxed text-muted">
              判断说明（旧候选，暂无逐字原文依据）：
              {candidate.scout_rationale}
            </p>
          ) : null}
        </div>
      ) : null}

      <details className="group">
        <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-chip px-1.5 py-0.5 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary">
          <span className="text-caption text-muted transition-transform group-open:rotate-90">
            ▶
          </span>
          <span>支持来源</span>
          <span className="font-mono text-muted">
            {candidate.supporting_source_count}
          </span>
        </summary>
        {candidate.supporting_sources.length === 0 ? (
          <p className="mt-1.5 pl-1.5 text-caption text-muted">
            暂无可展示的采集来源。
          </p>
        ) : (
          <div className="atlas-flat-inset mt-2 max-h-40 divide-y divide-[var(--bg-subtle)] overflow-y-auto border border-[var(--border-default)] bg-[color-mix(in_srgb,var(--bg-canvas)_60%,transparent)] px-3">
            {candidate.supporting_sources.map((source) => {
              const url = safeHttpUrl(source.url);
              return (
                <div
                  key={source.evidence_source_id}
                  className="flex items-start justify-between gap-3 py-2"
                >
                  <div className="min-w-0">
                    <div className="truncate text-caption font-medium text-primary">
                      {source.title || "未命名来源"}
                    </div>
                    <div className="truncate font-mono text-caption text-muted">
                      {source.channel_name || "未知采集信源"} ·{" "}
                      {sourceTime(source)}
                    </div>
                  </div>
                  {url ? (
                    <a
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                      className="shrink-0 text-caption font-medium text-brand hover:underline"
                    >
                      原文 ↗
                    </a>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </details>

      <footer className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-[color-mix(in_srgb,var(--border-default)_70%,transparent)] pt-3">
        <span className="font-mono text-caption text-muted">
          最近 {formatSourceTime(candidate.last_seen_at)}
        </span>
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          <button
            type="button"
            onClick={onView}
            className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
          >
            查看
          </button>
          {rejudgeable ? (
            <button
              type="button"
              onClick={onRejudge}
              disabled={busy}
              className="atlas-candidate-rejudge rounded-control px-3 py-1 text-caption font-semibold text-brand transition-colors disabled:cursor-not-allowed disabled:opacity-50"
            >
              重新判断
            </button>
          ) : null}
          <button
            type="button"
            onClick={onDelete}
            disabled={busy}
            className="rounded-control px-2.5 py-1 text-caption font-medium text-muted transition-colors hover:bg-subtle hover:text-danger disabled:cursor-not-allowed disabled:opacity-50"
          >
            忽略
          </button>
          {confirmable ? (
            <button
              type="button"
              onClick={onPromote}
              disabled={busy}
              className="rounded-control bg-brand px-3 py-1 text-caption font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50"
            >
              确认创建
            </button>
          ) : null}
        </div>
      </footer>
    </article>
  );
}

function ModalShell({
  title,
  description,
  busy,
  children,
  footer,
  onClose,
}: {
  title: string;
  description?: string;
  busy: boolean;
  children: ReactNode;
  footer: ReactNode;
  onClose: () => void;
}) {
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [busy, onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--overlay-scrim)] p-4 backdrop-blur-sm"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="candidate-modal-title"
        className="max-h-[calc(100vh-32px)] w-full max-w-lg overflow-y-auto rounded-panel bg-surface p-5 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--bg-subtle)] pb-3">
          <div>
            <h2
              id="candidate-modal-title"
              className="text-title font-bold text-primary"
            >
              {title}
            </h2>
            {description ? (
              <p className="mt-0.5 text-caption text-muted">
                {description}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label="关闭"
            className="text-muted transition-colors hover:text-primary disabled:cursor-not-allowed"
          >
            ✕
          </button>
        </div>
        <div className="mt-4 space-y-3">{children}</div>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          {footer}
        </div>
      </div>
    </div>
  );
}

function PromoteCandidateModal({
  candidate,
  busy,
  onClose,
  onSubmit,
}: {
  candidate: DomainCandidate;
  busy: boolean;
  onClose: () => void;
  onSubmit: (allowNoSources: boolean) => Promise<void>;
}) {
  const [allowNoSources, setAllowNoSources] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const planItems = candidate.source_plan.items ?? [];
  const effectiveBusy = busy || submitting;

  const submit = async () => {
    setSubmitting(true);
    setLocalError(null);
    try {
      await onSubmit(allowNoSources);
    } catch (error) {
      setLocalError(errorMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalShell
      title={`确认创建领域：${candidate.candidate_name}`}
      description="确认后才会创建种子领域、领域根节点与信源订阅。"
      busy={effectiveBusy}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={effectiveBusy}
            className="rounded-control bg-subtle px-3 py-1.5 text-body text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={effectiveBusy}
            className={`rounded-control px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)] transition-colors ${
              effectiveBusy
                ? "cursor-not-allowed bg-[var(--text-muted)]"
                : "bg-brand"
            }`}
          >
            {effectiveBusy ? "创建中…" : "确认创建"}
          </button>
        </>
      }
    >
      <div className="space-y-2 rounded-control bg-subtle px-3 py-2.5 text-caption text-secondary">
        <p>
          <span className="text-muted">名称：</span>
          {candidate.candidate_name}
        </p>
        <p>
          <span className="text-muted">领域定义：</span>
          {candidate.description || "尚未生成"}
        </p>
        <p>
          <span className="text-muted">信源：</span>
          {planItems.length} 个
        </p>
        <p className="text-muted">名称创建后不可修改。</p>
      </div>
      {planItems.length === 0 ? (
        <label className="flex items-start gap-2 rounded-control bg-subtle px-3 py-2.5 text-caption text-review">
          <input
            type="checkbox"
            checked={allowNoSources}
            onChange={(event) =>
              setAllowNoSources(event.target.checked)
            }
            className="mt-0.5 h-4 w-4 accent-[var(--color-brand)]"
          />
          <span>
            当前没有有效信源。勾选“暂无信源先创建”后，领域会以空图谱创建，稍后可再补信源。
          </span>
        </label>
      ) : null}
      {localError ? (
        <p className="text-caption text-danger">{localError}</p>
      ) : null}
    </ModalShell>
  );
}

function DeleteCandidateModal({
  candidate,
  busy,
  onClose,
  onSubmit,
}: {
  candidate: DomainCandidate;
  busy: boolean;
  onClose: () => void;
  onSubmit: () => Promise<void>;
}) {
  const [localError, setLocalError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const effectiveBusy = busy || submitting;

  const submit = async () => {
    setSubmitting(true);
    setLocalError(null);
    try {
      await onSubmit();
    } catch (error) {
      setLocalError(errorMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalShell
      title={`忽略候选：${candidate.candidate_name}`}
      busy={effectiveBusy}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={effectiveBusy}
            className="rounded-control bg-subtle px-3 py-1.5 text-body text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={effectiveBusy}
            className={`rounded-control px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)] transition-colors ${
              effectiveBusy
                ? "cursor-not-allowed bg-[var(--text-muted)]"
                : "bg-[var(--status-danger)]"
            }`}
          >
            {effectiveBusy ? "删除中…" : "永久删除"}
          </button>
        </>
      }
    >
      <p className="text-body leading-relaxed text-secondary">
        候选卡、判断记录与进行中的任务会被彻底删除，不保留“已忽略”记录。以后仍可重新提出同一方向。
      </p>
      {localError ? (
        <p className="text-caption text-danger">{localError}</p>
      ) : null}
    </ModalShell>
  );
}

export function CandidatePool({
  onOpenDomain,
  onOpenSettings,
}: {
  onOpenDomain?: () => void;
  onOpenSettings?: () => void;
}) {
  const [editing, setEditing] = useState<DomainCandidate | null>(
    null,
  );
  const [promoting, setPromoting] =
    useState<DomainCandidate | null>(null);
  const [deleting, setDeleting] =
    useState<DomainCandidate | null>(null);

  const query = useCandidates({
    status: "PENDING_CONFIRMATION",
    origin: "ALL",
  });
  const sourcesQuery = useDataSources();
  const patchCandidate = usePatchCandidate();
  const rejudgeCandidate = useRejudgeCandidate();
  const promoteCandidate = usePromoteCandidateCard();
  const deleteCandidate = useDeleteCandidate();
  const { showToast } = useToast();

  const items = useMemo(
    () => query.data?.items ?? [],
    [query.data],
  );
  const sources = sourcesQuery.data?.items ?? [];
  const busy =
    patchCandidate.isPending ||
    rejudgeCandidate.isPending ||
    promoteCandidate.isPending ||
    deleteCandidate.isPending;

  const editingCandidate = editing
    ? items.find((candidate) => candidate.id === editing.id) ??
      editing
    : null;

  const sourcesError = sourcesQuery.isError
    ? sourcesQuery.error instanceof Error
      ? sourcesQuery.error.message
      : "加载数据信源失败。"
    : null;

  const handleSave = async (
    candidate: DomainCandidate,
    patch: CandidatePatchInput,
  ) => {
    await patchCandidate.mutateAsync({
      candidateId: candidate.id,
      patch,
    });
    setEditing(null);
    showToast(
      `候选【${candidate.candidate_name}】的方案已保存。`,
      "success",
    );
  };

  const handleRejudge = async (candidate: DomainCandidate) => {
    try {
      await rejudgeCandidate.mutateAsync(candidate.id);
      showToast(
        `已提交【${candidate.candidate_name}】的重新判断，完成后候选状态会自动更新。`,
        "info",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handlePromote = async (
    candidate: DomainCandidate,
    allowNoSources: boolean,
  ) => {
    await promoteCandidate.mutateAsync({
      candidateId: candidate.id,
      payload: {
        create_active: true,
        allow_no_sources: allowNoSources,
      },
    });
    setPromoting(null);
    showToast(
      `候选【${candidate.candidate_name}】已创建为领域。`,
      "success",
    );
    onOpenDomain?.();
  };

  const handleDelete = async (candidate: DomainCandidate) => {
    await deleteCandidate.mutateAsync(candidate.id);
    setDeleting(null);
    showToast(
      `候选【${candidate.candidate_name}】已删除。`,
      "info",
    );
  };

  return (
    <div className="space-y-4">
      <p className="text-caption text-muted">
        通过判断的领域提案在这里等待确认；确认创建后才会生成种子领域、领域根节点与信源订阅。确认前可在“查看”中编辑名称、定义与信源，忽略会彻底删除候选与判断记录。
      </p>

      {query.isLoading ? (
        <p className="py-8 text-body text-secondary">
          正在加载候选领域…
        </p>
      ) : query.isError || !query.data ? (
        <div className="atlas-card space-y-2 p-6">
          <p className="text-body text-danger">
            {query.error instanceof Error
              ? query.error.message
              : "加载候选领域失败。"}
          </p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="text-body font-medium text-brand hover:underline"
          >
            重试
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="atlas-card p-6">
          <p className="text-body font-semibold text-primary">
            暂无待确认候选领域
          </p>
          <p className="mt-1 text-caption leading-relaxed text-muted">
            双击 Atlas 悬浮球，描述想持续追踪的方向；Atlas 会先做联网核验与领域判断，通过后才会出现在这里。
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((candidate) => (
            <CandidateCard
              key={candidate.id}
              candidate={candidate}
              busy={busy}
              onView={() => setEditing(candidate)}
              onRejudge={() => void handleRejudge(candidate)}
              onPromote={() => setPromoting(candidate)}
              onDelete={() => setDeleting(candidate)}
            />
          ))}
        </div>
      )}

      {editingCandidate ? (
        <CandidateEditorModal
          key={editingCandidate.id}
          candidate={editingCandidate}
          sources={sources}
          sourcesLoading={sourcesQuery.isLoading}
          sourcesError={sourcesError}
          saving={patchCandidate.isPending}
          readOnly={
            editingCandidate.rejudging ||
            editingCandidate.status === "PROMOTED"
          }
          onClose={() => setEditing(null)}
          onSave={(patch) =>
            handleSave(editingCandidate, patch)
          }
          onOpenSettings={onOpenSettings}
        />
      ) : null}

      {promoting ? (
        <PromoteCandidateModal
          key={promoting.id}
          candidate={promoting}
          busy={promoteCandidate.isPending}
          onClose={() => setPromoting(null)}
          onSubmit={(allowNoSources) =>
            handlePromote(promoting, allowNoSources)
          }
        />
      ) : null}

      {deleting ? (
        <DeleteCandidateModal
          key={deleting.id}
          candidate={deleting}
          busy={deleteCandidate.isPending}
          onClose={() => setDeleting(null)}
          onSubmit={() => handleDelete(deleting)}
        />
      ) : null}
    </div>
  );
}
