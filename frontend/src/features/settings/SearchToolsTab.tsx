import {
  useEffect,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { useToast } from "../../components/Toast";
import type {
  SearchTool,
  SearchToolProviderSpec,
  SearchToolProviderType,
  SearchToolStatus,
} from "../../lib/types";
import { formatSourceTime } from "../sources/sourceFormat";
import {
  useCreateSearchTool,
  useDeleteSearchTool,
  useSearchTools,
  useTestSearchTool,
  useUpdateSearchTool,
} from "./queries";

const inputClass =
  "w-full rounded-control border border-[var(--border-default)] bg-canvas px-3 py-2 text-body text-primary placeholder:text-muted transition-colors focus:border-[var(--color-brand)] disabled:cursor-not-allowed disabled:text-muted";

interface FormState {
  providerType: SearchToolProviderType;
  name: string;
  endpoint: string;
  apiKey: string;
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

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function fallbackForm(
  providers: SearchToolProviderSpec[],
): FormState {
  const spec = providers[0];
  return {
    providerType: spec?.provider_type ?? "TAVILY",
    name: spec?.name ?? "Tavily",
    endpoint: spec?.default_endpoint ?? "https://api.tavily.com",
    apiKey: "",
  };
}

function formFromTool(tool: SearchTool): FormState {
  return {
    providerType: tool.provider_type,
    name: tool.name,
    endpoint: tool.endpoint,
    apiKey: "",
  };
}

function statusLabel(status: SearchToolStatus): string {
  switch (status) {
    case "CONNECTED":
      return "已连接";
    case "UNTESTED":
      return "待测试";
    case "ERROR":
      return "连接失败";
    case "DISABLED":
      return "已停用";
  }
}

function statusClass(status: SearchToolStatus): string {
  switch (status) {
    case "CONNECTED":
      return "text-verified";
    case "UNTESTED":
      return "text-review";
    case "ERROR":
      return "text-danger";
    case "DISABLED":
      return "text-muted";
  }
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
      <label className="mb-1 block text-caption font-semibold text-secondary">
        {label}
      </label>
      {children}
    </div>
  );
}

export function SearchToolsTab() {
  const query = useSearchTools();
  const { showToast } = useToast();
  const createTool = useCreateSearchTool();
  const updateTool = useUpdateSearchTool();
  const deleteTool = useDeleteSearchTool();
  const testTool = useTestSearchTool();

  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(() => fallbackForm([]));

  const items = query.data?.items ?? [];
  const providers = query.data?.providers ?? [];
  const editingTool =
    editingId === null
      ? null
      : items.find((tool) => tool.id === editingId) ?? null;
  const saving = createTool.isPending || updateTool.isPending;
  const selectedProvider = providers.find(
    (provider) => provider.provider_type === form.providerType,
  );

  useEffect(() => {
    if (!editingId || !query.data) return;
    if (!query.data.items.some((tool) => tool.id === editingId)) {
      setEditingId(null);
      setFormOpen(false);
    }
  }, [editingId, query.data]);

  const openCreate = () => {
    setEditingId(null);
    setForm(fallbackForm(providers));
    setFormOpen(true);
  };

  const openEdit = (tool: SearchTool) => {
    setEditingId(tool.id);
    setForm(formFromTool(tool));
    setFormOpen(true);
  };

  const closeForm = () => {
    setEditingId(null);
    setFormOpen(false);
  };

  const handleProviderChange = (providerType: SearchToolProviderType) => {
    const spec = providers.find(
      (provider) => provider.provider_type === providerType,
    );
    setForm({
      providerType,
      name: spec?.name ?? providerType,
      endpoint: spec?.default_endpoint ?? "",
      apiKey: "",
    });
  };

  const handleSave = async () => {
    const name = form.name.trim();
    const endpoint = form.endpoint.trim();
    if (!name || !endpoint) {
      showToast("请填写工具名称与服务端点。", "error");
      return;
    }
    if (
      editingId === null &&
      selectedProvider?.requires_key &&
      !form.apiKey.trim()
    ) {
      showToast(
        `${selectedProvider.name} 需要 API Key，保存前会先测试连接。`,
        "error",
      );
      return;
    }
    try {
      if (editingId) {
        const snapshot = await updateTool.mutateAsync({
          toolId: editingId,
          patch: {
            name,
            endpoint,
            ...(form.apiKey.trim()
              ? { api_key: form.apiKey.trim() }
              : {}),
          },
        });
        const updated = snapshot.items.find(
          (tool) => tool.id === editingId,
        );
        if (updated?.status === "UNTESTED") {
          showToast(
            "已保存；端点已修改，请重新测试连接后再参与检索。",
            "info",
          );
        } else {
          showToast("检索工具已更新。", "success");
        }
      } else {
        const snapshot = await createTool.mutateAsync({
          provider_type: form.providerType,
          name,
          endpoint,
          ...(form.apiKey.trim()
            ? { api_key: form.apiKey.trim() }
            : {}),
        });
        const created = snapshot.items[snapshot.items.length - 1];
        if (created?.status === "CONNECTED") {
          showToast("检索工具已保存并测试连接。", "success");
        } else {
          showToast(
            "检索工具已保存，但连接测试未通过；请检查端点或 Key 后重试。",
            "error",
          );
        }
      }
      closeForm();
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleTest = async (tool: SearchTool) => {
    try {
      const response = await testTool.mutateAsync(tool.id);
      showToast(
        response.result.message,
        response.result.ok ? "success" : "error",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleToggle = async (tool: SearchTool) => {
    const nextStatus =
      tool.status === "DISABLED" ? "UNTESTED" : "DISABLED";
    try {
      await updateTool.mutateAsync({
        toolId: tool.id,
        patch: { status: nextStatus },
      });
      showToast(
        nextStatus === "DISABLED"
          ? `检索工具【${tool.name}】已停用，Atlas 与投喂核查将不再使用它。`
          : `检索工具【${tool.name}】已启用；测试连接成功后才会参与检索。`,
        nextStatus === "DISABLED" ? "info" : "success",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleDelete = async (tool: SearchTool) => {
    const confirmed = window.confirm(
      `删除检索工具【${tool.name}】？已保存的 API Key 将一并删除。`,
    );
    if (!confirmed) return;
    try {
      await deleteTool.mutateAsync(tool.id);
      if (editingId === tool.id) closeForm();
      showToast("检索工具已删除。", "success");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  if (query.isLoading) {
    return (
      <p className="py-8 text-body text-secondary">
        正在加载检索工具配置…
      </p>
    );
  }

  if (query.isError || !query.data) {
    return (
      <div className="space-y-2 py-8">
        <p className="text-body text-danger">
          {query.error instanceof Error
            ? query.error.message
            : "加载检索工具配置失败。"}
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

  const applyUrl = safeHttpUrl(selectedProvider?.apply_url);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="min-w-0 flex-1 text-caption leading-relaxed text-muted">
          配置 Tavily 或 SearXNG 后，Atlas 的 web_search 与对话投喂核查才能联网取证；
          未配置时仍可投喂，但事实核查会明确标记为“未验证”。
        </p>
        <button
          type="button"
          onClick={openCreate}
          className="shrink-0 rounded-control bg-brand px-3.5 py-1.5 text-caption font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors"
        >
          + 添加检索工具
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
          <div className="text-body font-bold text-primary">
            {editingId
              ? `编辑检索工具：${editingTool?.name ?? ""}`
              : "添加检索工具"}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="供应商">
              <select
                value={form.providerType}
                disabled={editingId !== null}
                onChange={(event) =>
                  handleProviderChange(
                    event.target.value as SearchToolProviderType,
                  )
                }
                className={inputClass}
              >
                {providers.map((provider) => (
                  <option
                    key={provider.provider_type}
                    value={provider.provider_type}
                  >
                    {provider.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="工具名称">
              <input
                type="text"
                value={form.name}
                onChange={(event) =>
                  setForm({ ...form, name: event.target.value })
                }
                placeholder="如：Primary Tavily"
                className={inputClass}
              />
            </Field>
          </div>

          {editingId ? (
            <p className="text-caption text-muted">
              供应商类型创建后不可修改；如需更换请新建工具。
            </p>
          ) : null}

          <Field label="服务端点">
            <input
              type="text"
              value={form.endpoint}
              onChange={(event) =>
                setForm({ ...form, endpoint: event.target.value })
              }
              placeholder={selectedProvider?.endpoint_placeholder}
              className={`${inputClass} font-mono`}
            />
          </Field>

          <Field label="API Key">
            <input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={form.apiKey}
              onChange={(event) =>
                setForm({ ...form, apiKey: event.target.value })
              }
              placeholder={
                editingTool?.has_key
                  ? `已保存 ${editingTool.api_key_hint ?? "••••"}，留空表示不更换`
                  : selectedProvider?.requires_key
                    ? "粘贴 API Key；保存前会先测试连接"
                    : "可选：仅 SearXNG 实例启用鉴权时填写"
              }
              className={inputClass}
            />
          </Field>

          {selectedProvider ? (
            <div className="space-y-1 text-caption leading-relaxed text-muted">
              <p>{selectedProvider.description}</p>
              {applyUrl ? (
                <a
                  href={applyUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="font-medium text-brand hover:underline"
                >
                  {selectedProvider.apply_text} ↗
                </a>
              ) : null}
              {editingTool?.last_error ? (
                <p className="text-danger">
                  最近错误：{editingTool.last_error}
                </p>
              ) : null}
            </div>
          ) : null}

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
              {saving
                ? "测试并保存中…"
                : editingId
                  ? "保存修改"
                  : "测试并保存"}
            </button>
          </div>
        </form>
      ) : null}

      {items.length === 0 ? (
        <div className="atlas-card p-6">
          <p className="text-body font-semibold text-primary">
            尚未配置检索与核验工具
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((tool) => {
            const testing = testTool.isPending;
            const busy = testing || updateTool.isPending;
            const accentColor =
              tool.status === "CONNECTED"
                ? "var(--status-verified)"
                : tool.status === "UNTESTED"
                  ? "var(--status-review)"
                  : tool.status === "ERROR"
                    ? "var(--status-danger)"
                    : "var(--border-default)";
            return (
              <article
                key={tool.id}
                className={`atlas-card atlas-candidate-card p-4 pl-6 ${
                  tool.status === "DISABLED" ? "opacity-80" : ""
                }`}
                style={
                  { "--candidate-accent": accentColor } as CSSProperties
                }
              >
                <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-body font-bold tracking-tight text-primary">
                        {tool.name}
                      </span>
                      <span
                        className={`atlas-status-pill ${statusClass(tool.status)}`}
                      >
                        <span
                          className={`atlas-status-dot ${
                            tool.status === "CONNECTED"
                              ? "atlas-live-dot"
                              : ""
                          }`}
                        />
                        <span>{statusLabel(tool.status)}</span>
                      </span>
                      <span className="rounded-chip border border-[var(--border-default)] bg-canvas px-1.5 py-0.5 font-mono text-caption font-medium text-secondary">
                        {tool.provider_name}
                      </span>
                      {tool.has_key ? (
                        <span className="font-mono text-caption text-muted">
                          Key {tool.api_key_hint ?? "••••"}
                        </span>
                      ) : (
                        <span className="text-caption text-muted">
                          {tool.requires_key ? "未保存 Key" : "无需 Key"}
                        </span>
                      )}
                    </div>
                    <div
                      className="truncate rounded-chip border border-[var(--border-default)]/80 bg-[var(--bg-canvas)]/80 px-2.5 py-1 font-mono text-caption text-secondary"
                      title={tool.endpoint}
                    >
                      {tool.endpoint}
                    </div>
                    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-caption text-muted">
                      <span>
                        最近测试：
                        <span className="font-mono text-secondary">
                          {formatSourceTime(tool.last_test_at)}
                        </span>
                      </span>
                      {tool.last_latency_ms !== null ? (
                        <span>
                          延迟：
                          <span className="font-mono text-secondary">
                            {tool.last_latency_ms} ms
                          </span>
                        </span>
                      ) : null}
                      {tool.status === "DISABLED" ? (
                        <span>不参与 Atlas 检索与投喂核查</span>
                      ) : tool.status !== "CONNECTED" ? (
                        <span className="text-review">
                          测试通过后才会参与检索
                        </span>
                      ) : null}
                      {tool.last_error ? (
                        <span
                          className="max-w-full truncate text-danger"
                          title={tool.last_error}
                        >
                          最近错误：{tool.last_error}
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-1.5 lg:justify-end">
                    <button
                      type="button"
                      onClick={() => void handleTest(tool)}
                      disabled={busy}
                      className="rounded-control border border-[var(--color-brand)]/35 bg-[var(--color-brand)]/5 px-2.5 py-1 text-caption font-semibold text-brand transition-colors hover:bg-[var(--color-brand)]/10 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {testing ? "测试中…" : "测试连接"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleToggle(tool)}
                      disabled={busy}
                      className={`rounded-control px-2.5 py-1 text-caption font-medium transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50 ${
                        tool.status === "DISABLED"
                          ? "text-verified"
                          : "text-review"
                      }`}
                    >
                      {tool.status === "DISABLED" ? "启用" : "停用"}
                    </button>
                    <button
                      type="button"
                      onClick={() => openEdit(tool)}
                      disabled={busy}
                      className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(tool)}
                      disabled={busy || deleteTool.isPending}
                      className="rounded-control px-2.5 py-1 text-caption font-medium text-muted transition-colors hover:bg-subtle hover:text-danger disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      删除
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
