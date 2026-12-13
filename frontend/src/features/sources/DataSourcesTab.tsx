import {
  useEffect,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { useToast } from "../../components/Toast";
import type {
  AuthorityTier,
  DataSource,
  DataSourceAdapterType,
  DataSourceCreateInput,
  SourceCategory,
} from "../../lib/types";
import { useUndoDomainSourceEvent } from "../domains/queries";
import {
  useCreateDataSource,
  useDataSourceEvents,
  useDataSources,
  useDeleteDataSource,
  useUpdateDataSource,
} from "./queries";
import {
  isUndoableSourceEvent,
  sourceEventActionLabel,
  sourceEventUndoPrompt,
} from "./sourceEventFormat";
import {
  FREQUENCY_PRESETS,
  adapterLabel,
  formatFetchInterval,
  formatSourceTime,
  isLastFetchStale,
  jobStatusLabel,
} from "./sourceFormat";
import {
  AUTHORITY_TIER_LABELS,
  SOURCE_CATEGORY_LABELS,
  SOURCE_CATEGORY_ORDER,
  sourceCategoryLabel,
} from "./sourceCategory";

type GithubKind = "repo" | "topic";
type GithubEvent = "release" | "commit" | "issue";
type WebSelectorFormat = "css" | "xpath";

interface FormState {
  name: string;
  adapterType: DataSourceAdapterType;
  sourceCategory: SourceCategory | "";
  authorityTier: AuthorityTier | "";
  endpoint: string;
  freqMode: string;
  freqCustom: string;
  arxivCategories: string;
  arxivMaxResults: string;
  arxivSortBy: "submittedDate" | "relevance";
  rssInclude: string;
  rssExclude: string;
  s2Fields: string;
  s2MaxResults: string;
  githubKind: GithubKind;
  githubEvents: GithubEvent[];
  webFormat: WebSelectorFormat;
  webItemSelector: string;
  webTitleSelector: string;
  webLinkSelector: string;
  webContentSelector: string;
  webInclude: string;
  webExclude: string;
}

const CUSTOM_FREQUENCY = "custom";
const DEFAULT_FREQUENCY = 21600;
const GITHUB_EVENTS: GithubEvent[] = ["release", "commit", "issue"];
const GITHUB_EVENT_LABELS: Record<GithubEvent, string> = {
  release: "Release",
  commit: "Commit",
  issue: "Issue",
};

const inputClass =
  "w-full rounded-control bg-subtle px-3 py-2 text-body text-primary placeholder:text-muted disabled:cursor-not-allowed disabled:text-muted";
const subtleButtonBase =
  "rounded-control bg-subtle px-2.5 py-1 text-body font-medium transition-colors";

function sourceButtonClass(
  disabled: boolean,
  tone: "brand" | "danger" | "secondary" | "review" | "verified" = "brand",
): string {
  if (disabled) {
    return `${subtleButtonBase} cursor-not-allowed text-muted`;
  }
  const tones: Record<string, string> = {
    brand: "text-brand hover:bg-[var(--bg-canvas)]",
    danger: "text-danger hover:bg-[var(--bg-canvas)]",
    secondary:
      "text-secondary hover:bg-[var(--bg-canvas)] hover:text-primary",
    review: "text-review hover:bg-[var(--bg-canvas)]",
    verified: "text-verified hover:bg-[var(--bg-canvas)]",
  };
  return `${subtleButtonBase} ${tones[tone]}`;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

const DEFAULT_S2_FIELDS = [
  "title",
  "abstract",
  "url",
  "publicationDate",
  "externalIds",
].join(", ");

function defaultForm(): FormState {
  return {
    name: "",
    adapterType: "ARXIV",
    sourceCategory: "",
    authorityTier: "",
    endpoint: "",
    freqMode: String(DEFAULT_FREQUENCY),
    freqCustom: "",
    arxivCategories: "",
    arxivMaxResults: "50",
    arxivSortBy: "submittedDate",
    rssInclude: "",
    rssExclude: "",
    s2Fields: DEFAULT_S2_FIELDS,
    s2MaxResults: "50",
    githubKind: "repo",
    githubEvents: ["release"],
    webFormat: "css",
    webItemSelector: "",
    webTitleSelector: "",
    webLinkSelector: "",
    webContentSelector: "",
    webInclude: "",
    webExclude: "",
  };
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function stringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
}

function formFromSource(source: DataSource): FormState {
  const config = source.adapter_config ?? {};
  const hasPreset = FREQUENCY_PRESETS.includes(source.fetch_interval_sec);
  const s2Fields = stringList(config.fields);
  const githubEvents = stringList(config.events).filter(
    (event): event is GithubEvent =>
      event === "release" || event === "commit" || event === "issue",
  );
  return {
    name: source.name,
    adapterType: source.adapter_type,
    sourceCategory: source.source_category,
    authorityTier: source.authority_tier,
    endpoint: source.endpoint_or_query,
    freqMode: hasPreset
      ? String(source.fetch_interval_sec)
      : CUSTOM_FREQUENCY,
    freqCustom: hasPreset ? "" : String(source.fetch_interval_sec),
    arxivCategories: stringList(config.categories).join(", "),
    arxivMaxResults:
      typeof config.max_results === "number" &&
      source.adapter_type === "ARXIV"
        ? String(config.max_results)
        : "50",
    arxivSortBy:
      config.sort_by === "relevance" ? "relevance" : "submittedDate",
    rssInclude: stringList(config.include_keywords).join(", "),
    rssExclude: stringList(config.exclude_keywords).join(", "),
    s2Fields:
      source.adapter_type === "SEMANTIC_SCHOLAR" && s2Fields.length > 0
        ? s2Fields.join(", ")
        : DEFAULT_S2_FIELDS,
    s2MaxResults:
      source.adapter_type === "SEMANTIC_SCHOLAR" &&
      typeof config.max_results === "number"
        ? String(config.max_results)
        : "50",
    githubKind: config.kind === "topic" ? "topic" : "repo",
    githubEvents:
      source.adapter_type === "GITHUB_TOPIC" && githubEvents.length > 0
        ? githubEvents
        : ["release"],
    webFormat: config.format === "xpath" ? "xpath" : "css",
    webItemSelector:
      typeof config.item_selector === "string"
        ? config.item_selector
        : "",
    webTitleSelector:
      typeof config.title_selector === "string"
        ? config.title_selector
        : "",
    webLinkSelector:
      typeof config.link_selector === "string"
        ? config.link_selector
        : "",
    webContentSelector:
      typeof config.content_selector === "string"
        ? config.content_selector
        : "",
    webInclude: stringList(config.include_keywords).join(", "),
    webExclude: stringList(config.exclude_keywords).join(", "),
  };
}

function buildPayload(form: FormState): DataSourceCreateInput {
  const name = form.name.trim();
  const endpoint = form.endpoint.trim();
  if (!name || !endpoint) {
    throw new Error("请填写信源通道名称与端点/查询。");
  }
  const isHttpUrl = /^https?:\/\//i.test(endpoint);
  if (
    (form.adapterType === "RSS_ATOM" ||
      form.adapterType === "WEB_MONITOR") &&
    !isHttpUrl
  ) {
    throw new Error(
      form.adapterType === "RSS_ATOM"
        ? "RSS / Atom 订阅需要填写合法的 http(s) URL。"
        : "网页监控需要填写合法的 http(s) 页面 URL。",
    );
  }
  if (
    (form.adapterType === "ARXIV" ||
      form.adapterType === "SEMANTIC_SCHOLAR") &&
    isHttpUrl
  ) {
    throw new Error(
      form.adapterType === "ARXIV"
        ? "arXiv 请填写 search_query 表达式（如 cat:cs.AI），不要填写完整 API URL。"
        : "Semantic Scholar 请填写检索查询词，不要填写完整 API URL。",
    );
  }
  if (form.adapterType === "GITHUB_TOPIC") {
    if (form.githubKind === "repo") {
      if (
        !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\/[A-Za-z0-9_.-]{1,100}$/.test(
          endpoint,
        )
      ) {
        throw new Error(
          "GitHub 仓库请填写 owner/repo 格式，如 octocat/Hello-World。",
        );
      }
    } else if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(endpoint)) {
      throw new Error(
        "GitHub Topic 仅支持字母、数字、点、下划线或连字符。",
      );
    }
  }
  const interval =
    form.freqMode === CUSTOM_FREQUENCY
      ? Number.parseInt(form.freqCustom, 10)
      : Number.parseInt(form.freqMode, 10);
  if (!Number.isFinite(interval) || interval < 60) {
    throw new Error("抓取间隔最小 60 秒。");
  }

  let adapterConfig: Record<string, unknown> = {};
  if (form.adapterType === "ARXIV") {
    const maxResults =
      form.arxivMaxResults.trim() === ""
        ? 50
        : Number.parseInt(form.arxivMaxResults, 10);
    if (
      !Number.isFinite(maxResults) ||
      maxResults < 1 ||
      maxResults > 200
    ) {
      throw new Error("单次最大条数需在 1–200 之间。");
    }
    adapterConfig = {
      categories: splitList(form.arxivCategories),
      max_results: maxResults,
      sort_by: form.arxivSortBy,
    };
  } else if (form.adapterType === "SEMANTIC_SCHOLAR") {
    const maxResults =
      form.s2MaxResults.trim() === ""
        ? 50
        : Number.parseInt(form.s2MaxResults, 10);
    if (
      !Number.isFinite(maxResults) ||
      maxResults < 1 ||
      maxResults > 100
    ) {
      throw new Error("Semantic Scholar 单次最大条数需在 1–100 之间。");
    }
    adapterConfig = {
      fields: splitList(form.s2Fields),
      max_results: maxResults,
    };
  } else if (form.adapterType === "RSS_ATOM") {
    adapterConfig = {
      include_keywords: splitList(form.rssInclude),
      exclude_keywords: splitList(form.rssExclude),
    };
  } else if (form.adapterType === "GITHUB_TOPIC") {
    const events: GithubEvent[] =
      form.githubKind === "topic" ? ["release"] : form.githubEvents;
    if (events.length === 0) {
      throw new Error("至少选择一种 GitHub 事件类型。");
    }
    adapterConfig = { kind: form.githubKind, events };
  } else if (form.adapterType === "WEB_MONITOR") {
    const itemSelector = form.webItemSelector.trim();
    if (!itemSelector) {
      throw new Error(
        "网页监控需要填写条目选择器（CSS 或 XPath）。",
      );
    }
    const config: Record<string, unknown> = {
      format: form.webFormat,
      item_selector: itemSelector,
      include_keywords: splitList(form.webInclude),
      exclude_keywords: splitList(form.webExclude),
    };
    const titleSelector = form.webTitleSelector.trim();
    const linkSelector = form.webLinkSelector.trim();
    const contentSelector = form.webContentSelector.trim();
    if (titleSelector) config.title_selector = titleSelector;
    if (linkSelector) config.link_selector = linkSelector;
    if (contentSelector) config.content_selector = contentSelector;
    adapterConfig = config;
  }

  return {
    name,
    adapter_type: form.adapterType,
    endpoint_or_query: endpoint,
    adapter_config: adapterConfig,
    source_category: form.sourceCategory || undefined,
    authority_tier: form.authorityTier || undefined,
    fetch_interval_sec: interval,
  };
}

function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div>
      <label className="mb-1 block text-caption text-muted">
        {label}
      </label>
      {children}
    </div>
  );
}

export function DataSourcesTab() {
  const query = useDataSources();
  const { showToast } = useToast();
  const createSource = useCreateDataSource();
  const updateSource = useUpdateDataSource();
  const deleteSource = useDeleteDataSource();
  const undoSourceEvent = useUndoDomainSourceEvent();

  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(defaultForm);
  const [eventsSourceId, setEventsSourceId] = useState<
    string | null
  >(null);
  const [categoryFilter, setCategoryFilter] = useState<
    SourceCategory | "ALL"
  >("ALL");

  const items = query.data?.items ?? [];
  const filteredItems =
    categoryFilter === "ALL"
      ? items
      : items.filter(
          (source) => source.source_category === categoryFilter,
        );
  const activeCount = filteredItems.filter(
    (source) => source.status === "ACTIVE",
  ).length;
  const eventsSource =
    items.find((source) => source.id === eventsSourceId) ?? null;
  const eventsQuery = useDataSourceEvents(
    eventsSourceId,
    undefined,
    eventsSourceId !== null,
  );
  const editingSource =
    editingId === null
      ? null
      : items.find((source) => source.id === editingId) ?? null;
  const fieldsLocked = editingSource?.active_job != null;
  const saving = createSource.isPending || updateSource.isPending;

  const toggleGithubEvent = (event: GithubEvent) => {
    setForm((current) => ({
      ...current,
      githubEvents: current.githubEvents.includes(event)
        ? current.githubEvents.filter((item) => item !== event)
        : [...current.githubEvents, event],
    }));
  };

  useEffect(() => {
    if (!editingId || !query.data) return;
    if (!query.data.items.some((source) => source.id === editingId)) {
      setEditingId(null);
      setFormOpen(false);
    }
  }, [editingId, query.data]);

  const openCreate = () => {
    setEditingId(null);
    setForm(defaultForm());
    setFormOpen(true);
  };

  const openEdit = (source: DataSource) => {
    setEditingId(source.id);
    setForm(formFromSource(source));
    setFormOpen(true);
  };

  const closeForm = () => {
    setEditingId(null);
    setFormOpen(false);
  };

  const handleSave = async () => {
    try {
      const payload = buildPayload(form);
      if (editingId) {
        await updateSource.mutateAsync({
          sourceId: editingId,
          patch: {
            name: payload.name,
            endpoint_or_query: payload.endpoint_or_query,
            adapter_config: payload.adapter_config,
            source_category: payload.source_category,
            authority_tier: payload.authority_tier,
            fetch_interval_sec: payload.fetch_interval_sec,
          },
        });
        showToast(`已更新信源【${payload.name}】。`, "success");
      } else {
        await createSource.mutateAsync(payload);
        showToast(
          `已添加信源【${payload.name}】。请前往领域演化为领域订阅该信源。`,
          "success",
        );
      }
      closeForm();
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleToggleStatus = async (source: DataSource) => {
    const nextStatus = source.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
    try {
      await updateSource.mutateAsync({
        sourceId: source.id,
        patch: { status: nextStatus },
      });
      if (nextStatus === "PAUSED") {
        showToast(
          source.active_job
            ? `信源【${source.name}】已暂停，当前抓取任务完成后生效。`
            : `信源【${source.name}】已暂停（不参与定时采集）。`,
          "info",
        );
      } else {
        showToast(`信源【${source.name}】已启用。`, "success");
      }
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleDelete = async (source: DataSource) => {
    if (source.active_job) {
      showToast(
        `信源【${source.name}】正在抓取，暂不能删除，请等待任务完成。`,
        "error",
      );
      return;
    }
    const subscriptionHint =
      source.bound_domain_count > 0
        ? `该信源正被 ${source.bound_domain_count} 个领域订阅，删除后订阅将解除；`
        : "";
    const confirmed = window.confirm(
      `删除信源【${source.name}】？${subscriptionHint}历史 sources 证据与处理行会保留（channel_id 置空）。`,
    );
    if (!confirmed) return;
    try {
      const result = await deleteSource.mutateAsync(source.id);
      if (editingId === source.id) closeForm();
      showToast(
        `信源通道已删除${
          result.deleted_subscription_count > 0
            ? `，已解除 ${result.deleted_subscription_count} 个领域订阅`
            : ""
        }；历史证据与处理行已保留。`,
        "success",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleUndoSourceEvent = async (
    event: NonNullable<
      typeof eventsQuery.data
    >["items"][number],
  ) => {
    if (!event.domain_id) return;
    if (!window.confirm(sourceEventUndoPrompt(event))) return;
    try {
      await undoSourceEvent.mutateAsync({
        domainId: event.domain_id,
        eventId: event.id,
      });
      showToast("已撤销该信源管理操作，并记录新的用户事件。", "success");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  if (query.isLoading) {
    return (
      <p className="py-8 text-body text-secondary">正在加载数据信源…</p>
    );
  }

  if (query.isError || !query.data) {
    return (
      <div className="space-y-2 py-8">
        <p className="text-body text-danger">
          {query.error instanceof Error
            ? query.error.message
            : "加载数据信源失败。"}
        </p>
        <button
          type="button"
          onClick={() => void query.refetch()}
          className="text-body font-medium text-brand hover:underline"
        >
          重试
        </button>
      </div>
    );
  }

  const frequencyField = (
    <Field label="抓取间隔">
      <select
        value={form.freqMode}
        disabled={fieldsLocked}
        onChange={(event) =>
          setForm({ ...form, freqMode: event.target.value })
        }
        className={inputClass}
      >
        <option value="3600">每 1 小时</option>
        <option value="21600">每 6 小时</option>
        <option value="43200">每 12 小时</option>
        <option value="86400">每 24 小时</option>
        <option value={CUSTOM_FREQUENCY}>自定义…</option>
      </select>
      {form.freqMode === CUSTOM_FREQUENCY ? (
        <div className="mt-2 flex items-center gap-2">
          <input
            type="number"
            min={60}
            step={60}
            value={form.freqCustom}
            disabled={fieldsLocked}
            onChange={(event) =>
              setForm({
                ...form,
                freqCustom: event.target.value,
              })
            }
            placeholder="最小 60 秒"
            className={inputClass}
          />
          <span className="shrink-0 text-caption text-muted">秒</span>
        </div>
      ) : null}
    </Field>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-caption text-muted">
            管理全局 RSS、arXiv、Semantic Scholar、GitHub 与网页监控信源；未订阅的信源不参与定时采集。
          </p>
          {items.length > 0 ? (
            <label className="flex items-center gap-2 font-mono text-caption text-muted">
              类别
              <select
                id="sourceCategoryFilter"
                value={categoryFilter}
                onChange={(event) =>
                  setCategoryFilter(
                    event.target.value as SourceCategory | "ALL",
                  )
                }
                className="rounded-control border border-[var(--border-default)] bg-canvas px-2.5 py-1 font-sans text-caption text-primary transition-colors focus:border-[var(--color-brand)]"
              >
                <option value="ALL">全部类别</option>
                {SOURCE_CATEGORY_ORDER.map((category) => (
                  <option key={category} value={category}>
                    {SOURCE_CATEGORY_LABELS[category]}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <span className="font-mono text-caption text-muted">
            共 {filteredItems.length} 个 · {activeCount} 启用
          </span>
        </div>
        <button
          type="button"
          onClick={openCreate}
          className="shrink-0 rounded-control bg-brand px-3.5 py-1.5 text-caption font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors"
        >
          + 添加信源通道
        </button>
      </div>

      {formOpen ? (
        <form
          className="atlas-card space-y-3 p-5"
          onSubmit={(event) => {
            event.preventDefault();
            void handleSave();
          }}
        >
          {editingId ? (
            <div className="text-body font-semibold text-primary">
              编辑信源：{editingSource?.name ?? ""}
            </div>
          ) : null}
          {fieldsLocked ? (
            <p className="text-caption text-review">
              该信源正在抓取，仅可修改名称；端点、适配器配置与抓取频率需等待任务完成。
            </p>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="通道名称">
              <input
                type="text"
                value={form.name}
                onChange={(event) =>
                  setForm({ ...form, name: event.target.value })
                }
                placeholder="如：Nature AI RSS 流"
                className={inputClass}
              />
            </Field>
            <Field label="类型">
              <select
                value={form.adapterType}
                disabled={editingId !== null}
                onChange={(event) =>
                  setForm({
                    ...form,
                    adapterType: event.target
                      .value as DataSourceAdapterType,
                  })
                }
                className={inputClass}
              >
                <option value="ARXIV">arXiv 论文流</option>
                <option value="SEMANTIC_SCHOLAR">
                  Semantic Scholar 检索
                </option>
                <option value="RSS_ATOM">RSS / Atom 订阅</option>
                <option value="GITHUB_TOPIC">
                  GitHub 仓库 / Topic 动态
                </option>
                <option value="WEB_MONITOR">网页监控</option>
              </select>
            </Field>
          </div>
          {editingId ? (
            <p className="text-caption text-muted">
              适配器类型创建后不可修改，如需更换请新建信源。
            </p>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="信源类别（留空自动判断）">
              <select
                value={form.sourceCategory}
                disabled={fieldsLocked}
                onChange={(event) =>
                  setForm({
                    ...form,
                    sourceCategory: event.target
                      .value as SourceCategory | "",
                  })
                }
                className={inputClass}
              >
                <option value="">自动判断</option>
                {SOURCE_CATEGORY_ORDER.map((category) => (
                  <option key={category} value={category}>
                    {SOURCE_CATEGORY_LABELS[category]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="权威级别（留空按类别）">
              <select
                value={form.authorityTier}
                disabled={fieldsLocked}
                onChange={(event) =>
                  setForm({
                    ...form,
                    authorityTier: event.target
                      .value as AuthorityTier | "",
                  })
                }
                className={inputClass}
              >
                <option value="">按类别判断</option>
                {(
                  Object.keys(
                    AUTHORITY_TIER_LABELS,
                  ) as AuthorityTier[]
                ).map((tier) => (
                  <option key={tier} value={tier}>
                    {AUTHORITY_TIER_LABELS[tier]}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          <Field label="端点 / 查询 / Topic / 网址">
            <input
              type="text"
              value={form.endpoint}
              disabled={fieldsLocked}
              onChange={(event) =>
                setForm({ ...form, endpoint: event.target.value })
              }
              placeholder={
                form.adapterType === "ARXIV"
                  ? "如：cat:cs.AI OR cat:cs.RO"
                  : form.adapterType === "SEMANTIC_SCHOLAR"
                    ? "如：multi-agent systems"
                    : form.adapterType === "GITHUB_TOPIC"
                      ? form.githubKind === "repo"
                        ? "如：octocat/Hello-World"
                        : "如：machine-learning"
                      : form.adapterType === "RSS_ATOM"
                        ? "https://…/feed.xml"
                        : "https://…/news"
              }
              className={inputClass}
            />
          </Field>

          {form.adapterType === "ARXIV" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="分类（逗号分隔）">
                <input
                  type="text"
                  value={form.arxivCategories}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      arxivCategories: event.target.value,
                    })
                  }
                  placeholder="cs.AI, cs.RO"
                  className={inputClass}
                />
              </Field>
              <Field label="单次最大条数">
                <input
                  type="number"
                  min={1}
                  max={200}
                  value={form.arxivMaxResults}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      arxivMaxResults: event.target.value,
                    })
                  }
                  placeholder="50"
                  className={inputClass}
                />
              </Field>
            </div>
          ) : null}

          {form.adapterType === "RSS_ATOM" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="包含关键词（逗号分隔）">
                <input
                  type="text"
                  value={form.rssInclude}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      rssInclude: event.target.value,
                    })
                  }
                  placeholder="agent, robot"
                  className={inputClass}
                />
              </Field>
              <Field label="排除关键词（逗号分隔）">
                <input
                  type="text"
                  value={form.rssExclude}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      rssExclude: event.target.value,
                    })
                  }
                  placeholder="招聘, 广告"
                  className={inputClass}
                />
              </Field>
            </div>
          ) : null}

          {form.adapterType === "SEMANTIC_SCHOLAR" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="返回字段（逗号分隔）">
                <input
                  type="text"
                  value={form.s2Fields}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      s2Fields: event.target.value,
                    })
                  }
                  placeholder={DEFAULT_S2_FIELDS}
                  className={inputClass}
                />
              </Field>
              <Field label="单次最大条数">
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={form.s2MaxResults}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      s2MaxResults: event.target.value,
                    })
                  }
                  placeholder="50"
                  className={inputClass}
                />
              </Field>
            </div>
          ) : null}

          {form.adapterType === "GITHUB_TOPIC" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="抓取对象">
                <select
                  value={form.githubKind}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      githubKind: event.target.value as GithubKind,
                      githubEvents:
                        event.target.value === "topic"
                          ? ["release"]
                          : form.githubEvents,
                    })
                  }
                  className={inputClass}
                >
                  <option value="repo">仓库（owner/repo）</option>
                  <option value="topic">Topic（首版仅 Release）</option>
                </select>
              </Field>
              <Field label="事件类型">
                <div className="flex min-h-[38px] flex-wrap items-center gap-x-4 gap-y-2">
                  {GITHUB_EVENTS.map((event) => {
                    const disabled =
                      fieldsLocked ||
                      (form.githubKind === "topic" &&
                        event !== "release");
                    return (
                      <label
                        key={event}
                        className={`flex items-center gap-2 text-body ${
                          disabled ? "text-muted" : "text-secondary"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={form.githubEvents.includes(event)}
                          disabled={disabled}
                          onChange={() => toggleGithubEvent(event)}
                        />
                        {GITHUB_EVENT_LABELS[event]}
                      </label>
                    );
                  })}
                </div>
                {form.githubKind === "topic" ? (
                  <p className="mt-1 text-caption text-muted">
                    Topic 模式首版仅抓取每个公开仓库的最新 Release。
                  </p>
                ) : null}
              </Field>
            </div>
          ) : null}

          {form.adapterType === "WEB_MONITOR" ? (
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field label="选择器格式">
                  <select
                    value={form.webFormat}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webFormat: event.target
                          .value as WebSelectorFormat,
                      })
                    }
                    className={inputClass}
                  >
                    <option value="css">CSS 选择器</option>
                    <option value="xpath">XPath</option>
                  </select>
                </Field>
                <Field label="条目选择器（必填）">
                  <input
                    type="text"
                    value={form.webItemSelector}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webItemSelector: event.target.value,
                      })
                    }
                    placeholder={
                      form.webFormat === "css"
                        ? "article.card"
                        : "//article"
                    }
                    className={inputClass}
                  />
                </Field>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <Field label="标题选择器（可选）">
                  <input
                    type="text"
                    value={form.webTitleSelector}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webTitleSelector: event.target.value,
                      })
                    }
                    placeholder={
                      form.webFormat === "css" ? "h2" : ".//h2"
                    }
                    className={inputClass}
                  />
                </Field>
                <Field label="链接选择器（可选）">
                  <input
                    type="text"
                    value={form.webLinkSelector}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webLinkSelector: event.target.value,
                      })
                    }
                    placeholder={
                      form.webFormat === "css"
                        ? "h2 a"
                        : ".//h2/a/@href"
                    }
                    className={inputClass}
                  />
                </Field>
                <Field label="正文选择器（可选）">
                  <input
                    type="text"
                    value={form.webContentSelector}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webContentSelector: event.target.value,
                      })
                    }
                    placeholder={
                      form.webFormat === "css" ? "p" : ".//p"
                    }
                    className={inputClass}
                  />
                </Field>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field label="包含关键词（逗号分隔）">
                  <input
                    type="text"
                    value={form.webInclude}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webInclude: event.target.value,
                      })
                    }
                    placeholder="agent, robot"
                    className={inputClass}
                  />
                </Field>
                <Field label="排除关键词（逗号分隔）">
                  <input
                    type="text"
                    value={form.webExclude}
                    disabled={fieldsLocked}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        webExclude: event.target.value,
                      })
                    }
                    placeholder="招聘, 广告"
                    className={inputClass}
                  />
                </Field>
              </div>
            </div>
          ) : null}

          {form.adapterType === "ARXIV" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {frequencyField}
              <Field label="返回结果排序方式">
                <select
                  value={form.arxivSortBy}
                  disabled={fieldsLocked}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      arxivSortBy: event.target.value as
                        | "submittedDate"
                        | "relevance",
                    })
                  }
                  className={inputClass}
                >
                  <option value="submittedDate">最新提交</option>
                  <option value="relevance">相关度</option>
                </select>
              </Field>
            </div>
          ) : (
            frequencyField
          )}

          <div className="flex justify-end gap-2 border-t border-[var(--border-default)]/70 pt-3">
            <button
              type="button"
              onClick={closeForm}
              className="rounded-control border border-[var(--border-default)] bg-surface px-3.5 py-1.5 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-control bg-brand px-4 py-1.5 text-caption font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-45"
            >
              {saving ? "保存中…" : "确认保存"}
            </button>
          </div>
        </form>
      ) : null}

      {items.length === 0 ? (
        <div className="atlas-card p-6">
          <p className="text-body font-semibold text-primary">
            尚未添加数据信源
          </p>
          <p className="mt-1 text-caption text-muted">
            添加 arXiv 查询、Semantic Scholar 检索、RSS / Atom 订阅、GitHub 动态或网页监控源后，可在“领域演化”中为领域订阅；未订阅的信源不参与定时采集。
          </p>
        </div>
      ) : filteredItems.length === 0 ? (
        <div className="atlas-card p-6">
          <p className="text-body font-semibold text-primary">
            当前类别没有信源
          </p>
          <p className="mt-1 text-caption text-muted">
            切换到“全部类别”或添加一个
            {sourceCategoryLabel(categoryFilter as SourceCategory)}
            信源。
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {filteredItems.map((source) => {
            const activeJob = source.active_job;
            const isActive = source.status === "ACTIVE";
            const stale = isLastFetchStale(source);
            const domains =
              source.bound_domains.length > 0
                ? source.bound_domains
                    .map((domain) =>
                      domain.is_active
                        ? domain.name
                        : `${domain.name}（停用）`,
                    )
                    .join("、")
                : "未绑定领域";
            const accentColor = activeJob
              ? "var(--status-review)"
              : source.consecutive_failures > 0
                ? "var(--status-danger)"
                : isActive
                  ? "var(--status-verified)"
                  : "var(--border-default)";
            const statusTone = activeJob
              ? "text-review"
              : isActive
                ? "text-verified"
                : "text-muted";
            return (
              <article
                key={source.id}
                className={`atlas-card atlas-candidate-card p-4 pl-6 ${
                  isActive ? "" : "opacity-80"
                }`}
                style={
                  { "--candidate-accent": accentColor } as CSSProperties
                }
              >
                <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-body font-bold tracking-tight text-primary">
                        {source.name}
                      </span>
                      <span className={`atlas-status-pill ${statusTone}`}>
                        <span
                          className={`atlas-status-dot ${
                            activeJob || isActive
                              ? "atlas-live-dot"
                              : ""
                          }`}
                        />
                        <span>
                          {activeJob
                            ? jobStatusLabel(activeJob.status)
                            : isActive
                              ? "已启用"
                              : "已暂停（不参与定时采集）"}
                        </span>
                      </span>
                      <span className="rounded-chip border border-[var(--border-default)] bg-canvas px-1.5 py-0.5 font-mono text-caption font-medium text-secondary">
                        {adapterLabel(source.adapter_type)}
                      </span>
                      {source.source_category ? (
                        <span className="rounded-chip border border-[var(--border-default)] bg-canvas px-1.5 py-0.5 text-caption font-medium text-secondary">
                          {sourceCategoryLabel(source.source_category)}
                          {source.authority_tier === "PRIMARY"
                            ? " · 权威"
                            : ""}
                        </span>
                      ) : null}
                      {source.created_by === "WORKFLOW" ||
                      source.auto_managed ? (
                        <span className="rounded-chip border border-[var(--color-brand)]/30 bg-[var(--color-brand)]/5 px-1.5 py-0.5 text-caption font-semibold text-brand">
                          信源管理配置
                        </span>
                      ) : null}
                      {source.retired_at ? (
                        <span className="rounded-chip border border-[var(--border-default)] bg-subtle px-1.5 py-0.5 text-caption font-semibold text-muted">
                          已退役
                        </span>
                      ) : null}
                      <span
                        className="rounded-chip border border-[var(--border-default)] bg-canvas px-1.5 py-0.5 font-mono text-caption text-muted"
                        title="系统内部探测评分：最多 5 条样本的关键词命中率（75%）+ 样本覆盖（15%）+ 时效（10%），仅供参考。"
                      >
                        验证 {source.validation_status}
                        {source.quality_score !== null
                          ? ` · ${(source.quality_score * 100).toFixed(0)}分`
                          : ""}
                      </span>
                      {isActive &&
                      source.active_bound_domain_count === 0 ? (
                        <span className="rounded-chip border border-[var(--border-default)] bg-subtle px-1.5 py-0.5 text-caption font-medium text-muted">
                          无激活领域订阅（不参与定时采集）
                        </span>
                      ) : null}
                    </div>

                    <div
                      className="truncate rounded-chip border border-[var(--border-default)]/80 bg-[var(--bg-canvas)]/80 px-2.5 py-1 font-mono text-caption text-secondary"
                      title={source.endpoint_or_query}
                    >
                      {source.endpoint_or_query}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-caption text-muted">
                      <span title={domains}>
                        绑定领域：
                        <span className="font-medium text-secondary">
                          {source.bound_domain_count > 0
                            ? `${source.bound_domain_count} 个`
                            : "无激活订阅"}
                        </span>
                      </span>
                      <span>
                        频率：
                        <span className="font-mono text-secondary">
                          {formatFetchInterval(
                            source.fetch_interval_sec,
                          )}
                        </span>
                      </span>
                      <span>
                        最近成功：
                        <span
                          className={`font-mono ${
                            stale ? "text-review" : "text-secondary"
                          }`}
                        >
                          {formatSourceTime(source.last_fetched_at)}
                          {stale ? "（旧配置）" : ""}
                        </span>
                      </span>
                      <span>
                        最近尝试：
                        <span className="font-mono text-secondary">
                          {formatSourceTime(source.last_attempt_at)}
                        </span>
                      </span>
                      {activeJob ? (
                        <span className="font-mono text-review">
                          任务：
                          {jobStatusLabel(activeJob.status)} ·{" "}
                          {activeJob.job_id}
                        </span>
                      ) : null}
                      {source.consecutive_failures > 0 ? (
                        <span className="font-mono font-semibold text-danger">
                          连续失败：{source.consecutive_failures}
                        </span>
                      ) : null}
                      {source.consecutive_empty_fetches > 0 ? (
                        <span className="font-mono font-semibold text-review">
                          连续空结果：{source.consecutive_empty_fetches}
                        </span>
                      ) : null}
                      {source.last_error ? (
                        <span
                          className="max-w-full truncate text-danger"
                          title={source.last_error}
                        >
                          最近错误：{source.last_error}
                        </span>
                      ) : null}
                    </div>

                    {source.bound_domains.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5 pt-0.5">
                        {source.bound_domains.map((domain) => (
                          <span
                            key={domain.id}
                            className="rounded-chip border border-[var(--border-default)]/70 bg-canvas px-2 py-0.5 text-caption text-muted"
                          >
                            {domain.name} ·{" "}
                            {domain.bound_by === "WORKFLOW"
                              ? "信源管理"
                              : "我的"}{" "}
                            · {domain.coverage_status}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-1.5 lg:justify-end">
                    <button
                      type="button"
                      onClick={() => void handleToggleStatus(source)}
                      disabled={updateSource.isPending}
                      className={`rounded-control border border-[var(--border-default)] bg-surface px-2.5 py-1 text-caption font-medium transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50 ${
                        isActive ? "text-review" : "text-verified"
                      }`}
                    >
                      {isActive ? "暂停" : "启动"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setEventsSourceId(source.id)}
                      className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
                    >
                      审计记录
                    </button>
                    <button
                      type="button"
                      onClick={() => openEdit(source)}
                      className="rounded-control px-2.5 py-1 text-caption font-medium text-brand transition-colors hover:bg-subtle"
                    >
                      编辑
                    </button>
                    {activeJob ? null : (
                      <button
                        type="button"
                        onClick={() => void handleDelete(source)}
                        disabled={deleteSource.isPending}
                        className="rounded-control px-2.5 py-1 text-caption font-medium text-muted transition-colors hover:bg-subtle hover:text-danger disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        删除
                      </button>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {eventsSource ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--overlay-scrim)] p-4 backdrop-blur-sm"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget) {
              setEventsSourceId(null);
            }
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="source-events-title"
            className="max-h-[80vh] w-full max-w-2xl overflow-y-auto rounded-panel bg-surface p-5 shadow-float"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="source-events-title"
                  className="text-title font-bold text-primary"
                >
                  信源审计：{eventsSource.name}
                </h3>
                <p className="mt-1 text-caption text-muted">
                  绑定、解绑、暂停、退役与恢复记录；最近一条信源管理
                  操作可在此核对原因并撤销。
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEventsSourceId(null)}
                className={sourceButtonClass(false, "secondary")}
              >
                关闭
              </button>
            </div>
            {eventsQuery.isLoading ? (
              <p className="py-6 text-body text-secondary">
                正在加载审计记录…
              </p>
            ) : eventsQuery.isError ? (
              <p className="py-6 text-body text-danger">
                {errorMessage(eventsQuery.error)}
              </p>
            ) : (eventsQuery.data?.items.length ?? 0) === 0 ? (
              <p className="py-6 text-body text-secondary">
                暂无审计记录。
              </p>
            ) : (
              <div className="mt-4 space-y-1.5">
                {eventsQuery.data?.items.map((event) => (
                  <div
                    key={event.id}
                    className="rounded-control bg-subtle px-3 py-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-caption">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-primary">
                          {sourceEventActionLabel(event.action)}
                        </span>
                        {event.domain_id ? (
                          <span className="text-secondary">
                            {eventsSource.bound_domains.find(
                              (domain) =>
                                domain.id === event.domain_id,
                            )?.name ?? event.domain_id}
                          </span>
                        ) : null}
                        <span className="text-secondary">
                          {event.actor === "USER"
                            ? "用户"
                            : event.actor === "WORKFLOW"
                              ? "信源管理"
                              : "系统"}
                        </span>
                        <span className="text-muted">
                          {formatSourceTime(event.created_at)}
                        </span>
                      </div>
                      {isUndoableSourceEvent(event) ? (
                        <button
                          type="button"
                          disabled={undoSourceEvent.isPending}
                          onClick={() =>
                            void handleUndoSourceEvent(event)
                          }
                          className="font-medium text-brand hover:underline disabled:cursor-not-allowed disabled:text-muted"
                        >
                          撤销
                        </button>
                      ) : null}
                    </div>
                    {event.reason ? (
                      <p className="mt-1 text-caption leading-relaxed text-secondary">
                        {event.reason}
                      </p>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
