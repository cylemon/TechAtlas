import { useEffect, useMemo, useState } from "react";

import { ApiError } from "../../lib/api";
import type {
  CandidatePatchInput,
  CandidateSourcePlanItem,
  DataSource,
  DomainCandidate,
  SourceCategory,
} from "../../lib/types";
import {
  SOURCE_CATEGORY_LABELS,
  SOURCE_CATEGORY_ORDER,
  sourceCategoryLabel,
} from "../sources/sourceCategory";
import {
  adapterLabel,
  formatSourceTime,
} from "../sources/sourceFormat";
import {
  ADMISSION_BLOCKING_PREFIX,
  admissionDecisionLabel,
  admissionReasons,
  isAdmissionRejected,
} from "./candidateAdmission";
import {
  useCandidateSourceRejections,
  useReevaluateCandidateSourceRejection,
  useRestoreCandidateSourceRejection,
} from "./queries";

const inputClass =
  "w-full rounded-control bg-subtle px-3 py-2 text-body text-primary placeholder:text-muted disabled:cursor-not-allowed disabled:text-muted";

const DEFAULT_REQUIRED_CATEGORIES: SourceCategory[] = [
  "OFFICIAL",
  "CODE",
  "MEDIA",
  "COMMUNITY",
];

const PLAN_STATUS_LABELS: Record<string, string> = {
  NOT_REQUESTED: "准备中",
  PENDING: "待生成",
  DISCOVERING: "后台发现中",
  READY: "已生成",
  NO_MATCH: "暂无匹配",
  FAILED: "生成失败",
  STALE: "需更新",
};

interface CandidateEditorModalProps {
  candidate: DomainCandidate;
  sources: DataSource[];
  sourcesLoading: boolean;
  sourcesError: string | null;
  saving: boolean;
  readOnly?: boolean;
  onClose: () => void;
  onSave: (patch: CandidatePatchInput) => Promise<void>;
  onOpenSettings?: () => void;
}

function sameList(left: string[], right: string[]): boolean {
  if (left.length !== right.length) return false;
  return left.every((value, index) => value === right[index]);
}

function sourceItemKey(
  item: CandidateSourcePlanItem,
): string {
  return (
    item.suggestion_id ??
    item.existing_source_id ??
    item.endpoint_or_query
  );
}

function errorDetails(error: unknown): string[] {
  if (!(error instanceof ApiError)) return [];
  const data =
    error.data && typeof error.data === "object"
      ? (error.data as Record<string, unknown>)
      : null;
  if (!data) return [];
  if (Array.isArray(data.errors)) {
    return data.errors.map(String);
  }
  if (typeof data.duplicate_domain_name === "string") {
    return [`已存在领域：${data.duplicate_domain_name}`];
  }
  if (typeof data.duplicate_candidate_id === "string") {
    return ["已存在同名候选领域。"];
  }
  if (typeof data.invalid_source_id === "string") {
    return ["信源方案引用了不存在的信源，请刷新后重试。"];
  }
  return [];
}

function blockingErrors(candidate: DomainCandidate): string[] {
  const validation = candidate.validation;
  return [
    ...(validation.hard_errors ?? []),
    ...(validation.charter_errors ?? []),
    ...(validation.admission_errors ?? []),
  ].filter((item, index, items) => items.indexOf(item) === index);
}

export function CandidateEditorModal({
  candidate,
  sources,
  sourcesLoading,
  sourcesError,
  saving,
  readOnly = false,
  onClose,
  onSave,
  onOpenSettings,
}: CandidateEditorModalProps) {
  const [name, setName] = useState(candidate.candidate_name);
  const [description, setDescription] = useState(
    candidate.description ?? "",
  );
  const [requiredCategories, setRequiredCategories] = useState<
    SourceCategory[]
  >(
    candidate.source_need.required_categories ??
      DEFAULT_REQUIRED_CATEGORIES,
  );
  const [selectedSourceIds, setSelectedSourceIds] = useState<string[]>(
    candidate.source_plan.items
      .filter(
        (item) =>
          item.mode === "EXISTING" && item.existing_source_id,
      )
      .map((item) => item.existing_source_id as string),
  );
  const [excludedNewKeys, setExcludedNewKeys] = useState<
    string[]
  >([]);
  const [localErrors, setLocalErrors] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [rejectedIds, setRejectedIds] = useState<string[]>(
    candidate.user_rejected_source_ids,
  );
  const rejectionsQuery = useCandidateSourceRejections(
    candidate.id,
  );
  const restoreRejection =
    useRestoreCandidateSourceRejection(candidate.id);
  const reevaluateRejection =
    useReevaluateCandidateSourceRejection(candidate.id);

  useEffect(() => {
    setRejectedIds(candidate.user_rejected_source_ids);
  }, [candidate.id, candidate.user_rejected_source_ids]);

  const rejections = rejectionsQuery.data?.items ?? [];

  const initialExistingIds = useMemo(
    () =>
      candidate.source_plan.items
        .filter(
          (item) =>
            item.mode === "EXISTING" && item.existing_source_id,
        )
        .map((item) => item.existing_source_id as string)
        .sort(),
    [candidate.source_plan.items],
  );

  const newSourceItems = useMemo(
    () =>
      candidate.source_plan.items.filter(
        (item) => item.mode === "NEW",
      ),
    [candidate.source_plan.items],
  );

  const close = () => {
    if (!saving && !submitting) onClose();
  };

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (!saving && !submitting) onClose();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose, saving, submitting]);

  const selectedSet = new Set(selectedSourceIds);
  const selectedSorted = [...selectedSourceIds].sort();
  const sourcePlanChanged =
    !sameList(selectedSorted, initialExistingIds) ||
    excludedNewKeys.length > 0;
  const initialRequiredCategories = [
    ...(candidate.source_need.required_categories ??
      DEFAULT_REQUIRED_CATEGORIES),
  ].sort();
  const requiredCategoriesChanged = !sameList(
    [...requiredCategories].sort(),
    initialRequiredCategories,
  );

  const toggleSource = (sourceId: string) => {
    if (readOnly) return;
    setSelectedSourceIds((current) =>
      current.includes(sourceId)
        ? current.filter((id) => id !== sourceId)
        : [...current, sourceId],
    );
  };

  const toggleRequiredCategory = (category: SourceCategory) => {
    if (readOnly) return;
    setRequiredCategories((current) =>
      current.includes(category)
        ? current.filter((item) => item !== category)
        : [...current, category],
    );
  };

  const buildSourcePlan = (): CandidatePatchInput["source_plan"] => {
    const existingItems: CandidateSourcePlanItem[] = sources
      .filter((source) => selectedSet.has(source.id))
      .map((source) => {
        const previous = candidate.source_plan.items.find(
          (item) =>
            item.mode === "EXISTING" &&
            item.existing_source_id === source.id,
        );
        return {
          mode: "EXISTING",
          existing_source_id: source.id,
          suggestion_id: previous?.suggestion_id,
          origin: "USER" as const,
          name: source.name,
          adapter_type: source.adapter_type,
          endpoint_or_query: source.endpoint_or_query,
          source_category: source.source_category,
          adapter_config: source.adapter_config,
          fetch_interval_sec: source.fetch_interval_sec,
          rationale: "用户在候选卡中选择的信源。",
          validation_status: "VALID",
          probe_summary: previous?.probe_summary,
          probed_at: previous?.probed_at,
        };
      });
    const acceptedNewItems = newSourceItems.filter(
      (item) => !excludedNewKeys.includes(sourceItemKey(item)),
    );
    const items = [...acceptedNewItems, ...existingItems];
    return {
      items,
      status: items.length > 0 ? "READY" : "NO_MATCH",
      rationale:
        candidate.source_plan.rationale ||
        "用户在候选卡中调整信源绑定。",
      checked_at: candidate.source_plan.checked_at,
    };
  };

  const submit = async () => {
    if (readOnly) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setLocalErrors(["候选名称不能为空。"]);
      return;
    }
    const patch: CandidatePatchInput = {};
    if (trimmedName !== candidate.candidate_name) {
      patch.candidate_name = trimmedName;
    }
    const trimmedDescription = description.trim();
    if (
      trimmedDescription !== (candidate.description ?? "").trim()
    ) {
      patch.description = trimmedDescription || null;
    }
    if (sourcePlanChanged) {
      patch.source_plan = buildSourcePlan();
    }
    if (requiredCategoriesChanged) {
      patch.required_categories = requiredCategories;
    }
    if (excludedNewKeys.length > 0) {
      patch.user_rejected_source_ids = Array.from(
        new Set([...rejectedIds, ...excludedNewKeys]),
      );
    }
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    setSubmitting(true);
    setLocalErrors([]);
    try {
      await onSave(patch);
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "保存候选失败。";
      const details = errorDetails(error);
      setLocalErrors(
        details.length > 0
          ? [message, ...details.filter((item) => item !== message)]
          : [message],
      );
    } finally {
      setSubmitting(false);
    }
  };

  const planStatus =
    candidate.source_plan_status || candidate.source_plan.status;
  const planLabel = PLAN_STATUS_LABELS[planStatus] ?? planStatus;
  const admissionDecision = candidate.admission.decision;
  const admissionLabel = admissionDecisionLabel(admissionDecision);
  const admissionRejected = isAdmissionRejected(candidate);
  const rejectionReasons = admissionRejected
    ? admissionReasons(candidate)
    : [];
  const relatedDomain =
    candidate.admission.related_domain_name ??
    candidate.admission.related_domain_id ??
    null;
  const relatedCandidate =
    candidate.admission.related_candidate_id ?? null;
  const hideAdmissionErrors = admissionRejected;
  const blocking = blockingErrors(candidate).filter((message) => {
    if (!hideAdmissionErrors) return true;
    const isAdmissionValidationError = (
      candidate.validation.admission_errors ?? []
    ).includes(message);
    return (
      !isAdmissionValidationError &&
      !message.startsWith(ADMISSION_BLOCKING_PREFIX)
    );
  });
  const softWarnings = candidate.validation.warnings ?? [];
  const originDomains = candidate.origin_domains.map(
    (origin) =>
      `${origin.domain_name}${origin.is_deleted ? "（已删除）" : ""}`,
  );
  const hasScoutJudgment = Boolean(
    candidate.cross_domain_scenario ||
      candidate.scout_rationale ||
      candidate.scout_evidence_quotes.length > 0,
  );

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
        aria-labelledby="candidate-editor-title"
        className="max-h-[calc(100vh-32px)] w-full max-w-3xl overflow-y-auto rounded-panel bg-surface p-5 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--bg-subtle)] pb-3">
          <div>
            <h2
              id="candidate-editor-title"
              className="text-title font-bold text-primary"
            >
              候选领域详情
            </h2>
            <p className="mt-0.5 text-caption text-muted">
              查看领域定义、判断依据与信源；确认创建前可修改名称、定义和信源绑定。
            </p>
          </div>
          <button
            type="button"
            onClick={close}
            disabled={saving || submitting}
            aria-label="关闭"
            className="text-muted transition-colors hover:text-primary disabled:cursor-not-allowed"
          >
            ✕
          </button>
        </div>

        <div className="mt-4 space-y-4">
          <div className="space-y-1.5 text-caption">
            {originDomains.length > 0 ? (
              <p className="text-secondary">
                <span className="text-muted">关联种子领域：</span>
                {originDomains.join("、")}
              </p>
            ) : null}
            {candidate.duplicate_hints.length > 0 ? (
              <div className="text-secondary">
                <p className="font-semibold text-review">
                  疑似重复（仅提示，未自动合并）
                </p>
                <ul className="mt-1 space-y-0.5 text-muted">
                  {candidate.duplicate_hints.map((hint) => (
                    <li key={`${hint.kind}-${hint.id}`}>
                      · {hint.kind === "DOMAIN" ? "已有领域" : "已有候选"}【
                      {hint.name}】相似度 {hint.similarity.toFixed(2)}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {blocking.length > 0 ? (
              <div className="text-danger">
                {blocking.map((message, index) => (
                  <p key={`${message}-${index}`}>· {message}</p>
                ))}
              </div>
            ) : null}
            {candidate.validation.failure ? (
              <p className="text-danger">
                判断失败：{candidate.validation.failure}
              </p>
            ) : null}
            {softWarnings.length > 0 ? (
              <div className="text-review">
                {softWarnings.map((message, index) => (
                  <p key={`${message}-${index}`}>· {message}</p>
                ))}
              </div>
            ) : null}
          </div>

          {admissionRejected ? (
            <div className="space-y-1.5 text-caption">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-review">
                  准入判断
                </span>
                <span className="font-medium text-primary">
                  {admissionLabel ?? "不适合作为领域"}
                </span>
                <span className="text-muted">（不适合作为领域）</span>
              </div>
              <ul className="space-y-0.5 text-secondary">
                {rejectionReasons.map((reason, index) => (
                  <li
                    key={`${reason}-${index}`}
                    className="leading-relaxed"
                  >
                    · {reason}
                  </li>
                ))}
              </ul>
              {relatedDomain || relatedCandidate ? (
                <p className="text-muted">
                  关联：
                  {relatedDomain
                    ? `已有领域「${relatedDomain}」`
                    : ""}
                  {relatedDomain && relatedCandidate ? "；" : ""}
                  {relatedCandidate
                    ? `已有候选 ${relatedCandidate}`
                    : ""}
                </p>
              ) : null}
            </div>
          ) : null}

          {hasScoutJudgment ? (
            <div className="space-y-1.5 text-caption">
              <span className="block font-semibold text-secondary">
                领域侦察判断
              </span>
              {candidate.cross_domain_scenario ? (
                <p className="leading-relaxed text-secondary">
                  {candidate.cross_domain_scenario}
                </p>
              ) : null}
              {candidate.scout_rationale ? (
                <p className="leading-relaxed text-muted">
                  模型判断说明（辅助）：
                  {candidate.scout_rationale}
                </p>
              ) : null}
              {candidate.scout_evidence_quotes.length > 0 ? (
                <div className="space-y-1">
                  <p className="font-semibold text-secondary">
                    原文依据（逐字）
                  </p>
                  {candidate.scout_evidence_quotes.map(
                    (evidence, index) => (
                      <p
                        key={`${evidence.source_id}-${index}`}
                        className="leading-relaxed text-secondary"
                      >
                        · {evidence.quote}
                      </p>
                    ),
                  )}
                </div>
              ) : null}
            </div>
          ) : null}

          <div>
            <label className="mb-1 block text-caption text-muted">
              标准领域名称
            </label>
            <input
              type="text"
              value={name}
              disabled={saving || submitting || readOnly}
              onChange={(event) => setName(event.target.value)}
              className={inputClass}
            />
          </div>

          <div>
            <label className="mb-1 block text-caption text-muted">
              领域定义
            </label>
            <textarea
              value={description}
              rows={4}
              disabled={saving || submitting || readOnly}
              onChange={(event) =>
                setDescription(event.target.value)
              }
              className={`${inputClass} resize-y`}
            />
            <p className="mt-1 text-caption text-muted">
              定义由领域判断执行单元生成；支持来源包含明确定义时会优先采用。
            </p>
          </div>

          <div>
            <span className="mb-1 block text-caption text-muted">
              必需信源类别
            </span>
            <div className="flex flex-wrap gap-x-4 gap-y-1.5">
              {SOURCE_CATEGORY_ORDER.map((category) => (
                <label
                  key={category}
                  className="flex cursor-pointer items-center gap-1.5 text-caption text-secondary"
                >
                  <input
                    type="checkbox"
                    checked={requiredCategories.includes(category)}
                    disabled={saving || submitting || readOnly}
                    onChange={() =>
                      toggleRequiredCategory(category)
                    }
                    className="h-4 w-4 accent-[var(--color-brand)] disabled:cursor-not-allowed"
                  />
                  {SOURCE_CATEGORY_LABELS[category]}
                </label>
              ))}
            </div>
            <p className="mt-1 text-caption text-muted">
              信源发现会优先补齐选中类别；官方、媒体与社区类别从已有信源或人工目录匹配，不编造地址。全部取消时恢复默认四类。
            </p>
          </div>

          <div>
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <span className="text-caption text-muted">
                信源（{candidate.source_plan.items.length} 个）
              </span>
              <span className="text-caption text-muted">
                方案状态：{planLabel}
              </span>
            </div>
            {candidate.source_plan.rationale ? (
              <p className="mb-1.5 text-caption leading-relaxed text-muted">
                {candidate.source_plan.rationale}
              </p>
            ) : null}
            {candidate.source_plan.checked_at ? (
              <p className="mb-1.5 text-caption text-muted">
                最近检查：
                {formatSourceTime(candidate.source_plan.checked_at)}
              </p>
            ) : null}
            {candidate.source_plan.items.length === 0 ? (
              <p className="mb-2 text-caption leading-relaxed text-muted">
                {planStatus === "DISCOVERING"
                  ? "正在发现匹配信源，完成后会出现在这里。"
                  : planStatus === "FAILED"
                    ? candidate.source_plan.error ||
                      "信源发现失败，可稍后重试或手动绑定。"
                    : "当前没有可用信源。可在下方手动勾选已有信源，或确认创建时选择“暂无信源先创建”。"}
              </p>
            ) : null}
            {sourcesLoading ? (
              <p className="py-3 text-caption text-muted">
                正在加载数据信源…
              </p>
            ) : sourcesError ? (
              <p className="py-3 text-caption text-danger">
                {sourcesError}
              </p>
            ) : sources.length === 0 ? (
              <div className="py-3 text-caption text-muted">
                <p>
                  尚未添加数据信源。可等待信源管理流程补齐，或先在系统设置中添加。
                </p>
                {onOpenSettings && !readOnly ? (
                  <button
                    type="button"
                    onClick={onOpenSettings}
                    className="mt-1 font-medium text-brand hover:underline"
                  >
                    前往系统设置添加信源
                  </button>
                ) : null}
              </div>
            ) : (
              <div className="max-h-48 space-y-1 overflow-y-auto">
                {sources.map((source) => {
                  const checked = selectedSet.has(source.id);
                  return (
                    <label
                      key={source.id}
                      className={`flex items-start gap-2 rounded-control px-2 py-1.5 transition-colors ${
                        readOnly
                          ? "cursor-default"
                          : "cursor-pointer"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={readOnly}
                        onChange={() => toggleSource(source.id)}
                        className="mt-0.5 h-4 w-4 accent-[var(--color-brand)] disabled:cursor-not-allowed"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="text-body font-medium text-primary">
                            {source.name}
                          </span>
                          <span className="rounded bg-surface px-1.5 py-0.5 text-caption text-secondary">
                            {adapterLabel(source.adapter_type)}
                          </span>
                          <span className="rounded bg-surface px-1.5 py-0.5 text-caption text-secondary">
                            {sourceCategoryLabel(source.source_category)}
                          </span>
                          {source.status === "PAUSED" ? (
                            <span className="text-caption text-muted">
                              已暂停
                            </span>
                          ) : null}
                        </span>
                        <span
                          className="block truncate font-mono text-caption text-muted"
                          title={source.endpoint_or_query}
                        >
                          {source.endpoint_or_query}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
            {newSourceItems.length > 0 ? (
              <div className="mt-2">
                <span className="mb-1 block text-caption text-muted">
                  {readOnly
                    ? "信源管理建议的新信源"
                    : "信源管理建议的新信源（取消勾选即忽略）"}
                </span>
                <div className="space-y-1">
                  {newSourceItems.map((item) => {
                    const key = sourceItemKey(item);
                    const checked =
                      !excludedNewKeys.includes(key);
                    return (
                      <label
                        key={key}
                        className={`flex items-start gap-2 rounded-control px-2 py-1.5 ${
                          readOnly
                            ? "cursor-default"
                            : "cursor-pointer"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={readOnly}
                          onChange={() =>
                            setExcludedNewKeys((current) =>
                              checked
                                ? [...current, key]
                                : current.filter(
                                    (value) => value !== key,
                                  ),
                            )
                          }
                          className="mt-0.5 h-4 w-4 accent-[var(--color-brand)] disabled:cursor-not-allowed"
                        />
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-1.5">
                            <span className="text-body font-medium text-primary">
                              {item.name}
                            </span>
                            <span className="rounded bg-surface px-1.5 py-0.5 text-caption text-secondary">
                              {adapterLabel(item.adapter_type)}
                            </span>
                            {item.source_category ? (
                              <span className="rounded bg-surface px-1.5 py-0.5 text-caption text-secondary">
                                {sourceCategoryLabel(
                                  item.source_category,
                                )}
                              </span>
                            ) : null}
                            <span className="text-caption text-brand">
                              信源管理建议
                            </span>
                          </span>
                          <span
                            className="block truncate font-mono text-caption text-muted"
                            title={item.endpoint_or_query}
                          >
                            {item.endpoint_or_query}
                          </span>
                          {item.probe_summary ? (
                            <span className="block text-caption text-muted">
                              {item.probe_summary}
                            </span>
                          ) : null}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : null}
          </div>

          {rejections.length > 0 ? (
            <div className="rounded-control bg-subtle px-3 py-2 text-caption">
              <p className="text-muted">
                已拒绝 {rejections.length} 个信源建议
              </p>
              <div className="mt-1 space-y-1">
                {rejections.map((item) => (
                  <div
                    key={item.rejection_id}
                    className="flex flex-wrap items-center gap-2"
                  >
                    <span
                      className="min-w-0 max-w-[16rem] truncate text-secondary"
                      title={
                        item.source_name ||
                        item.endpoint_or_query ||
                        item.source_key
                      }
                    >
                      {item.source_name ||
                        item.endpoint_or_query ||
                        item.source_key}
                    </span>
                    <span className="text-muted">
                      {item.origin === "USER"
                        ? "用户拒绝"
                        : "自动拒绝"}
                    </span>
                    {!readOnly &&
                    !saving &&
                    !restoreRejection.isPending &&
                    !reevaluateRejection.isPending ? (
                      <button
                        type="button"
                        onClick={() => {
                          const mutation =
                            item.origin === "USER"
                              ? restoreRejection
                              : reevaluateRejection;
                          void mutation
                            .mutateAsync(item.rejection_id)
                            .then((result) => {
                              setRejectedIds((current) =>
                                current.filter(
                                  (key) =>
                                    key !== result.source_key,
                                ),
                              );
                            });
                        }}
                        className="font-medium text-brand hover:underline"
                      >
                        {item.origin === "USER"
                          ? "恢复候选"
                          : "重新评估"}
                      </button>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {localErrors.length > 0 ? (
            <div className="text-caption text-danger">
              {localErrors.map((message, index) => (
                <p key={`${message}-${index}`}>{message}</p>
              ))}
            </div>
          ) : null}

          <div className="flex justify-end gap-2 border-t border-[var(--bg-subtle)] pt-3">
            <button
              type="button"
              onClick={close}
              disabled={saving || submitting}
              className="rounded-control bg-subtle px-3 py-1.5 text-body text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
            >
              {readOnly ? "关闭" : "取消"}
            </button>
            {readOnly ? null : (
              <button
                type="button"
                onClick={() => void submit()}
                disabled={saving || submitting}
                className={`rounded-control px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)] transition-colors ${
                  saving || submitting
                    ? "cursor-not-allowed bg-[var(--text-muted)]"
                    : "bg-brand"
                }`}
              >
                {saving || submitting ? "保存中…" : "保存"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
