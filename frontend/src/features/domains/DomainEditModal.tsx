import { useEffect, useState } from "react";

import type {
  DomainNameReview,
  DomainUpdateInput,
  SeedDomain,
  SourceCategory,
} from "../../lib/types";
import {
  SOURCE_CATEGORY_LABELS,
  SOURCE_CATEGORY_ORDER,
} from "../sources/sourceCategory";
import { useReviewDomainName } from "./queries";

const inputClass =
  "w-full rounded-control bg-subtle px-3 py-2 text-body text-primary placeholder:text-muted disabled:cursor-not-allowed disabled:text-muted";

function parseList(value: string): string[] {
  const seen = new Set<string>();
  const items: string[] = [];
  for (const raw of value.split(/[\n,，、;；]+/)) {
    const item = raw.trim();
    if (!item || seen.has(item.toLowerCase())) continue;
    seen.add(item.toLowerCase());
    items.push(item);
  }
  return items;
}

function listText(values: string[]): string {
  return values.join("\n");
}

export function DomainEditModal({
  domain,
  busy,
  onClose,
  onSave,
}: {
  domain: SeedDomain;
  busy: boolean;
  onClose: () => void;
  onSave: (patch: DomainUpdateInput) => Promise<void>;
}) {
  const [name, setName] = useState(domain.name);
  const [description, setDescription] = useState(
    domain.description ?? "",
  );
  const [aliases, setAliases] = useState(listText(domain.aliases));
  const [scopeIncludes, setScopeIncludes] = useState(
    listText(domain.scope_includes),
  );
  const [scopeExcludes, setScopeExcludes] = useState(
    listText(domain.scope_excludes),
  );
  const [keywords, setKeywords] = useState(
    listText(domain.keywords),
  );
  const [coreQuestions, setCoreQuestions] = useState(
    listText(domain.core_questions),
  );
  const [requiredCategories, setRequiredCategories] = useState<
    SourceCategory[]
  >(domain.required_categories ?? []);
  const [saving, setSaving] = useState(false);
  const reviewMutation = useReviewDomainName();
  const [review, setReview] = useState<DomainNameReview | null>(
    null,
  );
  const [reviewError, setReviewError] = useState<string | null>(
    null,
  );

  useEffect(() => {
    setReview(null);
    setReviewError(null);
  }, [name]);

  const nameChanged = name.trim() !== domain.name;
  const nameBlocked =
    nameChanged &&
    review !== null &&
    review.deterministic.valid === false;

  const runReview = async () => {
    const proposed = name.trim();
    if (!proposed || reviewMutation.isPending) return;
    setReviewError(null);
    try {
      const result = await reviewMutation.mutateAsync({
        domainId: domain.id,
        name: proposed,
      });
      setReview(result);
    } catch (caught) {
      setReview(null);
      setReviewError(
        caught instanceof Error ? caught.message : "AI 评审失败。",
      );
    }
  };

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy && !saving) onClose();
    };
    document.addEventListener("keydown", handleKeyDown);
    return () =>
      document.removeEventListener("keydown", handleKeyDown);
  }, [busy, onClose, saving]);

  const submit = async () => {
    if (saving || busy || nameBlocked) return;
    const cleanedName = name.trim();
    if (!cleanedName) return;
    setSaving(true);
    try {
      await onSave({
        name: cleanedName,
        description: description.trim() || null,
        aliases: parseList(aliases),
        scope_includes: parseList(scopeIncludes),
        scope_excludes: parseList(scopeExcludes),
        keywords: parseList(keywords),
        core_questions: parseList(coreQuestions),
        required_categories: requiredCategories,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[10000] flex items-center justify-center bg-[var(--overlay-scrim)] p-4 backdrop-blur-sm"
      role="presentation"
      onClick={(event) => {
        if (
          event.target === event.currentTarget &&
          !busy &&
          !saving
        ) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="domain-edit-title"
        className="flex max-h-[calc(100vh-32px)] w-full max-w-2xl flex-col rounded-panel bg-surface shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="border-b border-[var(--border-default)] px-5 py-4">
          <h2
            id="domain-edit-title"
            className="text-title font-semibold text-primary"
          >
            编辑领域
          </h2>
          <p className="mt-1 text-caption leading-relaxed text-muted">
            名称变更会同步更新领域根节点，旧名称会保留为别名。每行或逗号分隔一项。
          </p>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4">
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor="domain-name-input"
                className="text-caption font-semibold text-secondary"
              >
                领域名称
              </label>
              <button
                type="button"
                onClick={() => void runReview()}
                disabled={
                  !nameChanged ||
                  saving ||
                  busy ||
                  reviewMutation.isPending
                }
                className="rounded-control bg-subtle px-2 py-1 text-caption font-semibold text-brand transition-colors hover:bg-[var(--bg-canvas)] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {reviewMutation.isPending
                  ? "评审中…"
                  : "AI 评审"}
              </button>
            </div>
            <input
              id="domain-name-input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              className={inputClass}
              disabled={saving || busy}
            />
            {reviewError ? (
              <p className="text-caption text-danger">
                {reviewError}
              </p>
            ) : null}
            {review ? (
              <div className="space-y-1.5 rounded-control bg-subtle px-3 py-2 text-caption">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-secondary">
                    AI 评审
                  </span>
                  <span
                    className={
                      review.verdict === "SUITABLE"
                        ? "font-semibold text-verified"
                        : review.verdict ===
                            "NEEDS_ADJUSTMENT"
                          ? "font-semibold text-review"
                          : "font-semibold text-danger"
                    }
                  >
                    {review.verdict === "SUITABLE"
                      ? "适合"
                      : review.verdict ===
                          "NEEDS_ADJUSTMENT"
                        ? "建议调整"
                        : "不建议"}
                  </span>
                </div>
                {review.deterministic.errors.length > 0 ? (
                  <ul className="space-y-0.5 text-danger">
                    {review.deterministic.errors.map(
                      (error, index) => (
                        <li key={`${index}-${error}`}>· {error}</li>
                      ),
                    )}
                  </ul>
                ) : null}
                {review.assessment ? (
                  <div className="space-y-1 text-secondary">
                    <p>
                      贴合度：
                      {
                        {
                          GOOD: "贴合",
                          TOO_BROAD: "过宽",
                          TOO_NARROW: "过窄",
                          OFF_SCOPE: "偏离范围",
                          UNCLEAR: "不明确",
                        }[review.assessment.fit]
                      }
                    </p>
                    {review.assessment.overlap_notes ? (
                      <p>
                        重叠：{review.assessment.overlap_notes}
                      </p>
                    ) : null}
                    {review.assessment.marketing_risk ? (
                      <p>
                        风险：{review.assessment.marketing_risk}
                      </p>
                    ) : null}
                    {review.assessment.suggestions.length > 0 ? (
                      <div className="space-y-1">
                        <span className="text-muted">建议：</span>
                        <div className="flex flex-wrap gap-1.5">
                          {review.assessment.suggestions.map(
                            (suggestion) => (
                              <button
                                key={suggestion}
                                type="button"
                                onClick={() =>
                                  setName(suggestion)
                                }
                                className="rounded-control bg-surface px-2 py-1 text-caption font-medium text-brand transition-colors hover:bg-[var(--bg-canvas)]"
                              >
                                {suggestion}
                              </button>
                            ),
                          )}
                        </div>
                      </div>
                    ) : null}
                    {review.summary ? (
                      <p className="text-muted">
                        {review.summary}
                      </p>
                    ) : null}
                  </div>
                ) : (
                  <p className="text-muted">
                    {review.degraded
                      ? "AI 评审暂不可用，仅完成格式与唯一性校验。"
                      : review.summary}
                  </p>
                )}
              </div>
            ) : null}
          </div>

          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              领域描述
            </span>
            <textarea
              value={description}
              onChange={(event) =>
                setDescription(event.target.value)
              }
              rows={3}
              className={`${inputClass} resize-none`}
              disabled={saving || busy}
            />
          </label>

          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              别名
            </span>
            <textarea
              value={aliases}
              onChange={(event) => setAliases(event.target.value)}
              rows={2}
              className={`${inputClass} resize-none`}
              disabled={saving || busy}
            />
          </label>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="block space-y-1">
              <span className="text-caption font-semibold text-secondary">
                包含范围
              </span>
              <textarea
                value={scopeIncludes}
                onChange={(event) =>
                  setScopeIncludes(event.target.value)
                }
                rows={3}
                className={`${inputClass} resize-none`}
                disabled={saving || busy}
              />
            </label>
            <label className="block space-y-1">
              <span className="text-caption font-semibold text-secondary">
                排除范围
              </span>
              <textarea
                value={scopeExcludes}
                onChange={(event) =>
                  setScopeExcludes(event.target.value)
                }
                rows={3}
                className={`${inputClass} resize-none`}
                disabled={saving || busy}
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              关键词
            </span>
            <textarea
              value={keywords}
              onChange={(event) => setKeywords(event.target.value)}
              rows={3}
              className={`${inputClass} resize-none`}
              disabled={saving || busy}
            />
          </label>

          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              核心问题
            </span>
            <textarea
              value={coreQuestions}
              onChange={(event) =>
                setCoreQuestions(event.target.value)
              }
              rows={3}
              className={`${inputClass} resize-none`}
              disabled={saving || busy}
            />
          </label>

          <div className="space-y-1">
            <span className="text-caption font-semibold text-secondary">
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
                    disabled={saving || busy}
                    onChange={() =>
                      setRequiredCategories((current) =>
                        current.includes(category)
                          ? current.filter(
                              (item) => item !== category,
                            )
                          : [...current, category],
                      )
                    }
                    className="h-4 w-4 accent-[var(--color-brand)] disabled:cursor-not-allowed"
                  />
                  {SOURCE_CATEGORY_LABELS[category]}
                </label>
              ))}
            </div>
            <p className="text-caption text-muted">
              覆盖矩阵按这些类别检查缺口；全部取消时恢复默认四类。
            </p>
          </div>
        </div>

        <div className="flex justify-end gap-2 border-t border-[var(--border-default)] px-5 py-4">
          <button
            type="button"
            onClick={onClose}
            disabled={saving || busy}
            className="rounded-control bg-subtle px-4 py-2 text-body font-medium text-secondary transition-colors hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={
              saving || busy || !name.trim() || nameBlocked
            }
            className="rounded-control bg-brand px-4 py-2 text-body font-semibold text-[var(--text-on-solid)] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {saving ? "保存中…" : "保存"}
          </button>
        </div>
      </div>
    </div>
  );
}
