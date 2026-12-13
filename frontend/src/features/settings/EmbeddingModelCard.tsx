import { useEffect, useState } from "react";

import { useToast } from "../../components/Toast";
import type { Provider } from "../../lib/types";
import { formatSourceTime } from "../sources/sourceFormat";
import {
  useClearEmbeddingSelection,
  useEmbeddingStatus,
  useSaveEmbeddingSelection,
} from "./queries";

const selectClass =
  "mt-1 w-full rounded-control border border-[var(--border-default)] bg-canvas px-3 py-2 text-body text-primary transition-colors focus:border-[var(--color-brand)] disabled:cursor-not-allowed disabled:text-muted";

interface EmbeddingModelCardProps {
  providers: Provider[];
}

export function EmbeddingModelCard({
  providers,
}: EmbeddingModelCardProps) {
  const statusQuery = useEmbeddingStatus();
  const saveSelection = useSaveEmbeddingSelection();
  const clearSelection = useClearEmbeddingSelection();
  const { showToast } = useToast();

  const [providerId, setProviderId] = useState("");
  const [modelId, setModelId] = useState("");
  const [initialized, setInitialized] = useState(false);

  const status = statusQuery.data;
  const embeddingProviders = providers.filter((provider) =>
    provider.models.some(
      (model) => model.model_kind === "EMBEDDING" && model.enabled,
    ),
  );
  const selectedProvider =
    embeddingProviders.find(
      (provider) => provider.provider_id === providerId,
    ) ?? null;
  const models =
    selectedProvider?.models.filter(
      (model) => model.model_kind === "EMBEDDING" && model.enabled,
    ) ?? [];
  const busy = saveSelection.isPending || clearSelection.isPending;

  useEffect(() => {
    if (!status || initialized) return;
    setProviderId(status.provider_id ?? "");
    setModelId(status.model_id ?? "");
    setInitialized(true);
  }, [status, initialized]);

  const handleSave = async () => {
    if (!providerId || !modelId) {
      showToast("请选择向量检索的供应商与模型。", "error");
      return;
    }
    try {
      await saveSelection.mutateAsync({
        provider_id: providerId,
        model_id: modelId,
      });
      showToast(
        "已保存向量检索模型，后台将建立实体向量索引。",
        "success",
      );
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "保存向量模型失败。",
        "error",
      );
    }
  };

  const handleClear = async () => {
    if (
      !window.confirm(
        "移除向量检索模型？已生成的实体向量会被清空，search_graph 将退回名称/别名匹配。",
      )
    ) {
      return;
    }
    try {
      await clearSelection.mutateAsync();
      setProviderId("");
      setModelId("");
      showToast("已移除向量检索模型并清空实体向量。", "info");
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "移除向量模型失败。",
        "error",
      );
    }
  };

  if (statusQuery.isLoading) {
    return (
      <p className="text-caption text-muted">正在加载向量检索状态…</p>
    );
  }

  if (statusQuery.isError || !status) {
    return (
      <div className="space-y-1">
        <p className="text-caption text-danger">
          {statusQuery.error instanceof Error
            ? statusQuery.error.message
            : "加载向量检索状态失败。"}
        </p>
        <button
          type="button"
          onClick={() => void statusQuery.refetch()}
          className="text-caption font-medium text-brand hover:underline"
        >
          重试
        </button>
      </div>
    );
  }

  return (
    <div className="atlas-card flex h-full flex-col justify-between space-y-4 p-5">
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-2 border-b border-[var(--border-default)]/70 pb-3">
          <div>
            <h4 className="text-body font-bold text-primary">
              向量检索模型（Embedding）
            </h4>
            <p className="mt-0.5 text-caption text-muted">
              用于知识图谱实体语义去重与相似度检索
            </p>
          </div>
          <span
            className={`atlas-status-pill ${
              status.configured ? "text-verified" : "text-muted"
            }`}
          >
            <span className="atlas-status-dot" />
            <span>{status.configured ? "已配置" : "未配置"}</span>
          </span>
        </div>

        {status.configured ? (
          <div className="space-y-1 rounded-control border border-[var(--border-default)] bg-[var(--bg-canvas)]/70 px-3.5 py-2.5">
            <p className="font-mono text-caption font-semibold text-primary">
              {status.provider_name ?? status.provider_id} /{" "}
              {status.model_id}
              {status.dimension != null
                ? ` · ${status.dimension}D`
                : ""}
            </p>
            <p className="font-mono text-caption text-muted">
              已索引 {status.indexed_entity_count} /{" "}
              {status.total_entity_count} 实体
              {status.pending_entity_count > 0
                ? ` · 待索引 ${status.pending_entity_count}`
                : ""}
              {status.last_indexed_at
                ? ` · ${formatSourceTime(status.last_indexed_at)}`
                : ""}
            </p>
            {status.last_error ? (
              <p
                className="max-w-full truncate text-caption text-danger"
                title={status.last_error}
              >
                最近失败：{status.last_error}
              </p>
            ) : null}
          </div>
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block text-caption font-semibold text-secondary">
            供应商
            <select
              value={providerId}
              disabled={busy}
              onChange={(event) => {
                setProviderId(event.target.value);
                setModelId("");
              }}
              className={selectClass}
            >
              <option value="">选择供应商…</option>
              {embeddingProviders.map((provider) => (
                <option
                  key={provider.provider_id}
                  value={provider.provider_id}
                  disabled={!provider.connected}
                >
                  {provider.name}
                  {provider.connected ? "" : "（未连接）"}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-caption font-semibold text-secondary">
            向量模型
            <select
              value={modelId}
              disabled={
                busy || !selectedProvider?.connected || models.length === 0
              }
              onChange={(event) => setModelId(event.target.value)}
              className={selectClass}
            >
              <option value="">
                {selectedProvider
                  ? models.length === 0
                    ? "该供应商暂无可用模型"
                    : "选择模型…"
                  : "请先选择供应商"}
              </option>
              {models.map((model) => (
                <option key={model.model_id} value={model.model_id}>
                  {model.display_name}
                  {model.display_name !== model.model_id
                    ? `（${model.model_id}）`
                    : ""}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="flex justify-end gap-2 border-t border-[var(--border-default)]/70 pt-3">
        {status.configured ? (
          <button
            type="button"
            onClick={() => void handleClear()}
            disabled={busy}
            className="rounded-control border border-[var(--border-default)] bg-surface px-3.5 py-1.5 text-caption font-medium text-danger transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
          >
            移除向量模型
          </button>
        ) : null}
        <button
          type="button"
          onClick={() => void handleSave()}
          disabled={
            busy ||
            !providerId ||
            !modelId ||
            !selectedProvider?.connected
          }
          className="rounded-control bg-brand px-4 py-1.5 text-caption font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-45"
        >
          {saveSelection.isPending ? "保存中…" : "保存配置"}
        </button>
      </div>
    </div>
  );
}
