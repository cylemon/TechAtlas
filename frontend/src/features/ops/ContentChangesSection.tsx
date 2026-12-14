import { useEffect, useState } from "react";

import type { ContentChange } from "../../lib/types";
import { useContentChanges } from "./queries";

const KIND_LABELS: Record<string, string> = {
  PENDING: "待确认知识",
  SYSTEM: "系统变更",
  AI_INFERRED: "AI 推断",
};

const KIND_TONES: Record<string, string> = {
  PENDING: "text-review",
  SYSTEM: "text-secondary",
  AI_INFERRED: "text-[var(--status-inferred)]",
};

const TARGET_LABELS: Record<string, string> = {
  SOURCE: "信源",
  ENTITY: "实体",
  RELATION: "关系",
  CANDIDATE: "候选领域",
  JOB: "任务",
  SOURCE_EVENT: "信源事件",
  OTHER: "其他",
};

const selectClass =
  "rounded-control border border-[var(--border-default)] bg-surface px-3 py-1.5 text-caption font-medium text-primary";

function normalizeBackendTime(value: string): string {
  return /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
}

function formatDay(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(normalizeBackendTime(value));
  if (Number.isNaN(date.getTime())) return "—";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const part = (type: string) =>
    parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(normalizeBackendTime(value));
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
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

function statusLabel(change: ContentChange): string {
  if (change.status === "SUPERSEDED") {
    return change.kind === "PENDING" ? "已确认" : "已替代";
  }
  if (change.status === "DISMISSED") return "已忽略";
  return "";
}

export function ContentChangesSection({
  domains,
  initialDomainId = null,
  requestKey = 0,
}: {
  domains: Array<{ id: string; name: string }>;
  initialDomainId?: string | null;
  requestKey?: number;
}) {
  const [domainId, setDomainId] = useState<string | null>(
    initialDomainId,
  );
  const [kind, setKind] = useState<string | null>(null);
  const [days, setDays] = useState(30);
  const query = useContentChanges(domainId, kind, days);

  useEffect(() => {
    setDomainId(initialDomainId);
  }, [requestKey]);

  const changes =
    query.data?.pages.flatMap((page) => page.changes) ?? [];
  const total = query.data?.pages[0]?.total ?? 0;
  const groups: Array<{ day: string; items: ContentChange[] }> = [];
  for (const change of changes) {
    const day = formatDay(change.occurred_at ?? change.created_at);
    const last = groups[groups.length - 1];
    if (last && last.day === day) {
      last.items.push(change);
    } else {
      groups.push({ day, items: [change] });
    }
  }

  return (
    <div className="space-y-4">
      <p className="text-caption leading-relaxed text-muted">
        只读汇总待确认知识、信源变更、任务结果与 AI
        推断，可按领域、类型与时间范围筛选；确认操作仍在领域演化与 Action
        卡片完成。
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <select
          value={domainId ?? ""}
          onChange={(event) =>
            setDomainId(event.target.value || null)
          }
          aria-label="筛选领域"
          className={selectClass}
        >
          <option value="">全部领域</option>
          {domains.map((domain) => (
            <option key={domain.id} value={domain.id}>
              {domain.name}
            </option>
          ))}
        </select>
        <select
          value={kind ?? ""}
          onChange={(event) =>
            setKind(event.target.value || null)
          }
          aria-label="筛选类型"
          className={selectClass}
        >
          <option value="">全部类型</option>
          <option value="PENDING">待确认知识</option>
          <option value="SYSTEM">系统变更</option>
          <option value="AI_INFERRED">AI 推断</option>
        </select>
        <select
          value={days}
          onChange={(event) => setDays(Number(event.target.value))}
          aria-label="筛选时间范围"
          className={selectClass}
        >
          <option value={7}>近 7 天</option>
          <option value={30}>近 30 天</option>
          <option value={90}>近 90 天</option>
        </select>
        <span className="ml-auto font-mono text-caption text-muted">
          共 {total} 条
        </span>
        <button
          type="button"
          onClick={() => void query.refetch()}
          className="rounded-control border border-[var(--border-default)] bg-surface px-3 py-1.5 text-caption font-semibold text-secondary transition-colors hover:bg-subtle hover:text-primary"
        >
          刷新数据
        </button>
      </div>

      {query.isLoading ? (
        <p className="text-caption text-muted">
          正在加载内容变更…
        </p>
      ) : query.isError ? (
        <div className="border border-[var(--border-default)] bg-surface p-4">
          <p className="text-caption text-secondary">
            内容变更加载失败，请稍后重试。
          </p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="mt-2 text-caption font-medium text-brand hover:underline"
          >
            重试
          </button>
        </div>
      ) : changes.length === 0 ? (
        <p className="border border-[var(--border-default)] bg-subtle p-4 text-caption leading-relaxed text-secondary">
          当前范围内没有内容变更。
        </p>
      ) : (
        <div className="space-y-4">
          {groups.map((group) => (
            <section key={group.day} className="space-y-2">
              <h4 className="text-caption font-semibold text-secondary">
                {group.day}
              </h4>
              <ul
                className="atlas-staging-group divide-y divide-[var(--border-default)]/70"
                style={{ borderRadius: 0 }}
              >
                {group.items.map((change) => {
                  const citation = change.citation_entry;
                  const url = safeHttpUrl(citation?.url);
                  const citationLabel =
                    citation?.label || change.citation || "";
                  const status = statusLabel(change);
                  return (
                    <li
                      key={change.change_id}
                      className="atlas-staging-row px-4 py-3 text-caption"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold ${
                            KIND_TONES[change.kind] ??
                            "text-secondary"
                          }`}
                        >
                          {KIND_LABELS[change.kind] ?? change.kind}
                        </span>
                        <span className="text-caption text-secondary">
                          {change.domain_name || change.domain_id}
                        </span>
                        <span className="ml-auto font-mono text-caption text-muted">
                          {formatTime(
                            change.occurred_at ?? change.created_at,
                          )}
                        </span>
                      </div>
                      {change.title ? (
                        <p className="mt-1 text-caption font-semibold text-primary">
                          {change.title}
                        </p>
                      ) : null}
                      <p className="mt-1 text-body leading-relaxed text-secondary">
                        {change.text}
                      </p>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-caption text-muted">
                        <span>{change.briefing_date}</span>
                        {status ? <span>{status}</span> : null}
                        {change.target_type ? (
                          <span>
                            目标：
                            {TARGET_LABELS[change.target_type] ??
                              change.target_type}
                          </span>
                        ) : null}
                        {citationLabel ? (
                          url ? (
                            <a
                              href={url}
                              target="_blank"
                              rel="noreferrer"
                              className="max-w-full truncate font-medium text-brand hover:underline"
                            >
                              {citationLabel} ↗
                            </a>
                          ) : (
                            <span>{citationLabel}</span>
                          )
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
          {query.hasNextPage ? (
            <button
              type="button"
              onClick={() => void query.fetchNextPage()}
              disabled={query.isFetchingNextPage}
              className="w-full rounded-control border border-[var(--border-default)] bg-surface px-3 py-2 text-caption font-semibold text-secondary transition-colors hover:bg-subtle hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
            >
              {query.isFetchingNextPage
                ? "正在加载…"
                : "加载更多"}
            </button>
          ) : null}
        </div>
      )}
    </div>
  );
}
