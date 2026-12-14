import {
  useEffect,
  useMemo,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import type {
  Briefing,
  BriefingEntry,
  DataSourceAdapterType,
} from "../../lib/types";
import { useDomains } from "../domains/queries";
import { adapterLabel } from "../sources/sourceFormat";
import { useBriefings, useLatestBriefings } from "./queries";

const ALL_SCOPE = "ALL";
const SCOPE_STORAGE_KEY = "techatlas.briefingScope";

const TECH_KINDS = new Set([
  "NEWS",
  "VERIFIED_FACT",
  "CANDIDATE",
]);

interface FeedEntry {
  entry: BriefingEntry;
  briefing: Briefing;
  domainId: string;
  domainName: string;
}

function readStoredScope(): string {
  try {
    return (
      window.localStorage.getItem(SCOPE_STORAGE_KEY) || ALL_SCOPE
    );
  } catch {
    return ALL_SCOPE;
  }
}

function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== "string" || !value) return null;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" ||
      parsed.protocol === "https:"
      ? value
      : null;
  } catch {
    return null;
  }
}

function parseUtc(value?: string | null): Date | null {
  if (!value) return null;
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(value)
    ? value
    : `${value}Z`;
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function formatBriefingTime(value?: string | null): string {
  const date = parseUtc(value);
  if (!date) return "—";
  const clock = `${pad2(date.getHours())}:${pad2(
    date.getMinutes(),
  )}`;
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return `今天 ${clock}`;
  }
  const yesterday = new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate() - 1,
  );
  if (date.toDateString() === yesterday.toDateString()) {
    return `昨天 ${clock}`;
  }
  return `${pad2(date.getMonth() + 1)}-${pad2(
    date.getDate(),
  )} ${clock}`;
}

function entryTime(entry: BriefingEntry): number {
  return (
    parseUtc(entry.occurred_at || entry.created_at)?.getTime() ?? 0
  );
}

function tabLabel(name: string): string {
  const value = String(name || "").trim();
  const head = value.split("与")[0].trim();
  return (head || value).slice(0, 12);
}

function entrySource(briefing: Briefing, entry: BriefingEntry) {
  const citation = entry.citation
    ? briefing.citation_index[entry.citation]
    : undefined;
  const kind = citation?.kind ? String(citation.kind) : "来源";
  return {
    label: citation?.label || entry.citation || "未标注来源",
    kind,
    type:
      kind === "source"
        ? citation?.secondary
          ? adapterLabel(
              citation.secondary as DataSourceAdapterType,
            )
          : "信源"
        : kind.replace(/^信源\s*·\s*/, "") || "来源",
    url: safeHttpUrl(citation?.url),
  };
}

function entryFact(entry: BriefingEntry): string {
  let text = String(entry.text || "")
    .replace(/^扫描到新资讯：/, "")
    .trim();
  text = text.replace(/（未验证）(?=。|$)/, "");
  const scenario = entry.payload?.scenario;
  if (entry.kind === "CANDIDATE" && typeof scenario === "string") {
    const value = scenario.trim();
    if (value) return `跨界场景：${value}`;
  }
  return text;
}

function entrySignal(entry: BriefingEntry): number {
  const resonance = Number(entry.resonance_count) || 0;
  const support =
    Number(entry.payload?.supporting_source_count) || 0;
  return entry.kind === "CANDIDATE"
    ? Math.max(resonance, support)
    : resonance;
}

function Notice({
  title,
  hint,
}: {
  title: string;
  hint: string;
}) {
  return (
    <div className="rounded-control border border-dashed border-[var(--border-default)] bg-surface p-8 text-center">
      <p className="text-body font-semibold text-primary">{title}</p>
      <p className="mt-1 text-caption text-muted">{hint}</p>
    </div>
  );
}

function LoadingNotice({ text }: { text: string }) {
  return (
    <div className="rounded-control border border-dashed border-[var(--border-default)] bg-surface p-8 text-center text-body text-secondary">
      {text}
    </div>
  );
}

function ErrorNotice({
  onRetry,
  compact = false,
}: {
  onRetry: () => void;
  compact?: boolean;
}) {
  return (
    <div
      className={
        compact
          ? "rounded-control bg-surface px-3 py-2"
          : "rounded-control border border-dashed border-[var(--border-default)] bg-surface p-8 text-center"
      }
    >
      <p
        className={
          compact
            ? "text-caption text-secondary"
            : "text-body text-secondary"
        }
      >
        简报加载失败，请稍后重试。
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-2 text-caption font-medium text-brand hover:underline"
      >
        重试
      </button>
    </div>
  );
}

function BriefingEntryCard({
  item,
  scopeDomainName,
}: {
  item: FeedEntry;
  scopeDomainName: string | null;
}) {
  const { entry, briefing, domainName } = item;
  const source = entrySource(briefing, entry);
  const fact = entryFact(entry);
  const title = entry.title || source.label;
  const isCandidateSubject =
    entry.kind === "CANDIDATE" &&
    entry.target_type === "CANDIDATE" &&
    Boolean(entry.target_id);
  const subjectName =
    entry.subject_domain_name || domainName || "";
  const accent = entry.accent_color || "var(--border-default)";
  const showSubject =
    Boolean(subjectName) &&
    (scopeDomainName === null ||
      subjectName !== scopeDomainName);
  const signal = entrySignal(entry);
  const isExternalSource =
    source.kind === "source" ||
    source.kind.startsWith("信源");
  const time = formatBriefingTime(
    entry.occurred_at || entry.created_at,
  );
  const hasSide = signal > 0 || Boolean(source.url);

  return (
    <article
      className="atlas-entry-card"
      style={{ "--entry-accent": accent } as CSSProperties}
    >
      <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:gap-5">
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            {showSubject ? (
              <span
                className="inline-flex min-w-0 items-center gap-1.5 text-caption font-medium text-muted"
                title={subjectName}
              >
                {isCandidateSubject ? (
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{ background: accent }}
                    aria-hidden="true"
                  />
                ) : null}
                <span className="truncate">
                  {tabLabel(subjectName)}
                </span>
                {isCandidateSubject ? (
                  <>
                    <span className="shrink-0" aria-hidden="true">
                      ·
                    </span>
                    <span className="shrink-0">候选领域</span>
                  </>
                ) : null}
              </span>
            ) : null}
            <h3
              className="min-w-0 flex-1 truncate text-body font-bold text-primary"
              title={title}
            >
              {title}
            </h3>
          </div>
          <p className="mt-1 line-clamp-2 text-body leading-relaxed text-secondary">
            {fact}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-caption text-muted">
            {isExternalSource ? (
              <>
                <span className="font-medium text-secondary">
                  {source.label}
                </span>
                <span aria-hidden="true">·</span>
                <span>{source.type}</span>
                <span aria-hidden="true">·</span>
              </>
            ) : null}
            <span>{time}</span>
          </div>
        </div>
        {hasSide ? (
          <div className="flex shrink-0 items-center justify-between gap-3 border-t border-[var(--border-default)] pt-3 sm:w-[152px] sm:flex-col sm:items-end sm:justify-center sm:border-l sm:border-t-0 sm:pl-5 sm:pt-0">
            {signal > 0 ? (
              <div className="whitespace-nowrap text-body font-semibold text-primary">
                <span className="font-mono font-bold">
                  {signal}
                </span>{" "}
                <span className="text-secondary">
                  个信源报道
                </span>
              </div>
            ) : null}
            {source.url ? (
              <a
                href={source.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-caption font-semibold text-brand hover:underline"
              >
                原文 <span aria-hidden="true">↗</span>
              </a>
            ) : null}
          </div>
        ) : null}
      </div>
    </article>
  );
}

export function BriefingPage() {
  const domainsQuery = useDomains();
  const domains = domainsQuery.data?.items ?? [];
  const summariesQuery = useBriefings(null, {
    enabled: true,
    limit: 100,
  });
  const [scope, setScope] = useState<string>(readStoredScope);

  const domainsWithBriefings = useMemo(() => {
    const ids = new Set(
      (summariesQuery.data?.briefings ?? []).map(
        (item) => item.domain_id,
      ),
    );
    return domains.filter(
      (domain) =>
        domain.is_active !== false && ids.has(domain.id),
    );
  }, [domains, summariesQuery.data]);

  const scopesReady =
    domainsQuery.isSuccess && summariesQuery.isSuccess;

  const briefingDomainIds = useMemo(
    () => domainsWithBriefings.map((domain) => domain.id),
    [domainsWithBriefings],
  );

  const latestResults = useLatestBriefings(
    scopesReady ? briefingDomainIds : [],
  );

  const latestSettled =
    scopesReady &&
    latestResults.length === briefingDomainIds.length &&
    latestResults.every((result) => !result.isLoading);

  const domainsWithEntries = useMemo(() => {
    if (!scopesReady) return [];
    return domainsWithBriefings.filter((_, index) => {
      const briefing = latestResults[index]?.data?.briefing;
      if (!briefing) return false;
      return briefing.entries.some(
        (entry) =>
          TECH_KINDS.has(entry.kind) &&
          entry.status === "ACTIVE",
      );
    });
  }, [domainsWithBriefings, latestResults, scopesReady]);

  const scopeHasBriefings = domainsWithBriefings.some(
    (domain) => domain.id === scope,
  );
  const activeScope =
    scope === ALL_SCOPE
      ? ALL_SCOPE
      : !latestSettled && scopeHasBriefings
        ? scope
        : domainsWithEntries.some(
              (domain) => domain.id === scope,
            )
          ? scope
          : ALL_SCOPE;

  useEffect(() => {
    if (!scopesReady || !latestSettled) return;
    if (
      scope !== ALL_SCOPE &&
      !domainsWithEntries.some(
        (domain) => domain.id === scope,
      )
    ) {
      setScope(ALL_SCOPE);
    }
  }, [domainsWithEntries, latestSettled, scope, scopesReady]);

  useEffect(() => {
    try {
      window.localStorage.setItem(SCOPE_STORAGE_KEY, scope);
    } catch {
      // Persisting the selected scope is best effort.
    }
  }, [scope]);

  const scopeDomain =
    activeScope === ALL_SCOPE
      ? null
      : domains.find(
          (domain) => domain.id === activeScope,
        ) ?? null;

  const scopeIndex =
    activeScope === ALL_SCOPE
      ? -1
      : briefingDomainIds.indexOf(activeScope);
  const scopeResult =
    scopeIndex >= 0 ? latestResults[scopeIndex] : undefined;

  const feedEntries = useMemo(() => {
    const merged: FeedEntry[] = [];
    latestResults.forEach((result, index) => {
      const domainId = briefingDomainIds[index];
      if (
        activeScope !== ALL_SCOPE &&
        domainId !== activeScope
      ) {
        return;
      }
      const briefing = result.data?.briefing ?? null;
      if (!briefing) return;
      const domain =
        domains.find((item) => item.id === domainId) ?? null;
      const domainName =
        briefing.domain_name || domain?.name || domainId;
      briefing.entries.forEach((entry) => {
        if (!TECH_KINDS.has(entry.kind)) return;
        if (entry.status !== "ACTIVE") return;
        merged.push({
          entry,
          briefing,
          domainId,
          domainName,
        });
      });
    });
    if (activeScope === ALL_SCOPE) {
      merged.sort(
        (left, right) =>
          entryTime(right.entry) - entryTime(left.entry),
      );
    } else {
      merged.sort(
        (left, right) => left.entry.seq - right.entry.seq,
      );
    }
    return merged;
  }, [
    activeScope,
    briefingDomainIds,
    domains,
    latestResults,
  ]);

  const baseLoading =
    domainsQuery.isLoading || summariesQuery.isLoading;
  const baseError =
    domainsQuery.isError || summariesQuery.isError;
  const latestLoading =
    activeScope === ALL_SCOPE
      ? !latestSettled
      : scopeResult
        ? scopeResult.isLoading
        : !latestSettled;
  const latestFailed =
    activeScope === ALL_SCOPE
      ? latestResults.some((result) => result.isError)
      : scopeResult?.isError ?? false;

  const retry = () => {
    if (domainsQuery.isError) void domainsQuery.refetch();
    if (summariesQuery.isError) void summariesQuery.refetch();
    latestResults.forEach((result) => {
      if (result.isError) void result.refetch();
    });
  };

  const hasActiveBriefing =
    activeScope === ALL_SCOPE ||
    Boolean(scopeResult?.data?.briefing);

  const countLabel =
    baseLoading ||
    baseError ||
    latestLoading ||
    latestFailed ||
    !hasActiveBriefing
      ? ""
      : `${feedEntries.length} 条科技进展`;

  const tabs = [
    { id: ALL_SCOPE, label: "全部", full: "全部领域" },
    ...domainsWithEntries.map((domain) => ({
      id: domain.id,
      label: tabLabel(domain.name),
      full: domain.name,
    })),
  ];

  let body: ReactNode;
  if (baseError) {
    body = <ErrorNotice onRetry={retry} />;
  } else if (baseLoading) {
    body = <LoadingNotice text="正在加载科技风向…" />;
  } else if (latestLoading) {
    body = <LoadingNotice text="正在加载简报…" />;
  } else {
    body = (
      <>
        {latestFailed ? (
          <ErrorNotice compact onRetry={retry} />
        ) : null}
        {feedEntries.length > 0 ? (
          <div className="space-y-2.5">
            {feedEntries.map((item) => (
              <BriefingEntryCard
                key={`${item.domainId}-${item.entry.entry_id}`}
                item={item}
                scopeDomainName={
                  activeScope === ALL_SCOPE
                    ? null
                    : scopeDomain?.name ?? null
                }
              />
            ))}
          </div>
        ) : latestFailed ? null : hasActiveBriefing ? (
          <Notice
            title="本期暂无科技进展"
            hint="等待信源扫描与条目写入。"
          />
        ) : (
          <Notice
            title="暂无可展示的科技风向内容"
            hint="当前领域还没有简报条目。"
          />
        )}
      </>
    );
  }

  return (
    <div className="flex h-full flex-col bg-canvas">
      <div className="mx-auto flex w-full max-w-[1440px] items-center gap-4 px-6 py-3.5">
        <div className="flex min-w-0 flex-1 items-center gap-6 overflow-x-auto">
          {tabs.map((tab) => {
            const active = activeScope === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setScope(tab.id)}
                title={tab.full}
                className={`shrink-0 border-b-2 py-2 text-body transition-colors ${
                  active
                    ? "border-[var(--color-brand)] font-bold text-brand"
                    : "border-transparent font-medium text-secondary hover:text-primary"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
        <span className="shrink-0 text-right font-mono text-caption text-muted">
          {countLabel}
        </span>
      </div>
      <div className="mx-auto w-full max-w-[1440px] min-h-0 flex-1 px-6 pb-10">
        <div className="h-full space-y-4 overflow-y-auto">
          <p className="text-caption leading-relaxed text-muted">
            按领域汇总最新一期技术进展，只保留新资讯、已验证事实与跨界候选；系统类变更请到“运行观测 · 内容变更”查看。可切换领域页签浏览条目，查看信源报道数并打开原文。
          </p>
          {body}
        </div>
      </div>
    </div>
  );
}
