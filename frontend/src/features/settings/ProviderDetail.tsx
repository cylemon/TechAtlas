import { useEffect, useState } from "react";

import { ProviderIcon } from "../../components/ProviderIcon";
import { useToast } from "../../components/Toast";
import type {
  ModelAudit,
  ModelDelta,
  Provider,
  TestResult,
} from "../../lib/types";
import {
  useFetchRemoteModels,
  useRemoveKey,
  useSaveKey,
  useTestProvider,
  useUpdateProvider,
} from "../providers/queries";
import {
  providerStatusClass,
  providerStatusLabel,
  savedKeyStatusClass,
  savedKeyStatusLabel,
} from "../providers/status";

interface ProviderDetailProps {
  provider: Provider;
  onBack: () => void;
}

interface InlineResult {
  ok: boolean;
  msg: string;
  audit?: ModelAudit | null;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function modelMatchKey(modelId: string): string {
  return modelId.replace(/:latest$/i, "");
}

export function ProviderDetail({ provider, onBack }: ProviderDetailProps) {
  const { showToast } = useToast();
  const updateProvider = useUpdateProvider();
  const saveKey = useSaveKey();
  const removeKey = useRemoveKey();
  const testProvider = useTestProvider();
  const fetchRemoteModels = useFetchRemoteModels();

  const [endpointExpanded, setEndpointExpanded] = useState(false);
  const [endpointValue, setEndpointValue] = useState(provider.endpoint);
  const [keyDraft, setKeyDraft] = useState("");
  const [removeConfirm, setRemoveConfirm] = useState(false);
  const [testResult, setTestResult] = useState<InlineResult | null>(null);
  const [remoteModels, setRemoteModels] = useState<string[] | null>(null);
  const [remoteModelKinds, setRemoteModelKinds] = useState<
    Record<string, string>
  >({});
  const [remoteOpen, setRemoteOpen] = useState(false);
  const [remoteChecked, setRemoteChecked] = useState<Set<string>>(
    () => new Set(),
  );

  const localModelIds = new Set(provider.models.map((model) => model.model_id));
  const localMatchKeys = new Set(
    [...localModelIds].map((modelId) => modelMatchKey(modelId)),
  );
  const isModelAdded = (modelId: string) =>
    localMatchKeys.has(modelMatchKey(modelId));
  const issues = testResult?.audit?.issues ?? [];
  const remoteCheckedNew = [...remoteChecked].filter(
    (modelId) => !isModelAdded(modelId),
  );

  const busy =
    updateProvider.isPending ||
    saveKey.isPending ||
    removeKey.isPending ||
    testProvider.isPending ||
    fetchRemoteModels.isPending;

  useEffect(() => {
    setEndpointExpanded(false);
    setKeyDraft("");
    setRemoveConfirm(false);
    setTestResult(null);
    setRemoteModels(null);
    setRemoteModelKinds({});
    setRemoteOpen(false);
    setRemoteChecked(new Set());
  }, [provider.provider_id]);

  useEffect(() => {
    setEndpointValue(provider.endpoint);
  }, [provider.endpoint]);

  const applyTestResult = (result: TestResult) => {
    const audit = result.model_audit;
    setTestResult({
      ok: result.ok && (audit?.issues.length ?? 0) === 0,
      msg: result.message,
      audit,
    });
    if (audit?.performed && audit.remote_models.length > 0) {
      setRemoteModels(audit.remote_models);
      setRemoteModelKinds(audit.model_kinds ?? {});
    }
  };

  const summarizeTest = (result: TestResult): boolean =>
    result.ok && (result.model_audit?.issues.length ?? 0) === 0;

  const dropModelIssue = (modelId: string) => {
    setTestResult((current) => {
      if (!current?.audit) return current;
      const remaining = current.audit.issues.filter(
        (issue) => issue.model_id !== modelId,
      );
      if (remaining.length === current.audit.issues.length) return current;
      return {
        ...current,
        ok: remaining.length === 0,
        msg:
          remaining.length === 0
            ? "✓ 模型名称已修正。"
            : `${remaining.length} 个模型名称不可用：${remaining
                .map((issue) => issue.model_id)
                .join("、")}。`,
        audit: { ...current.audit, issues: remaining },
      };
    });
  };

  const ensureEndpointSaved = async (): Promise<string | null> => {
    const endpoint = endpointValue.trim();
    if (!endpoint) {
      setTestResult({ ok: false, msg: "服务端点不能为空。" });
      return null;
    }
    if (endpoint === provider.endpoint) return endpoint;
    try {
      await updateProvider.mutateAsync({
        providerId: provider.provider_id,
        endpoint,
      });
      return endpoint;
    } catch (error) {
      setTestResult({ ok: false, msg: errorMessage(error) });
      return null;
    }
  };

  const handleEndpointCommit = async () => {
    const endpoint = endpointValue.trim();
    if (!endpoint) {
      setEndpointValue(provider.endpoint);
      showToast("服务端点不能为空。", "error");
      return;
    }
    if (endpoint === provider.endpoint) return;
    try {
      await updateProvider.mutateAsync({
        providerId: provider.provider_id,
        endpoint,
      });
      setTestResult(null);
      showToast("服务端点已保存，请重新测试连接。", "success");
    } catch (error) {
      setEndpointValue(provider.endpoint);
      showToast(errorMessage(error), "error");
    }
  };

  const handleDetectOllama = async () => {
    const endpoint = await ensureEndpointSaved();
    if (!endpoint) return;
    try {
      const response = await testProvider.mutateAsync({
        providerId: provider.provider_id,
        endpoint,
      });
      applyTestResult(response.result);
      if (summarizeTest(response.result)) {
        showToast("Ollama 连接成功，服务地址已保存。", "success");
      } else {
        showToast(response.result.message, "error");
      }
    } catch (error) {
      const message = errorMessage(error);
      setTestResult({ ok: false, msg: message });
      showToast(message, "error");
    }
  };

  const handlePrimaryKeyAction = async () => {
    const endpoint = await ensureEndpointSaved();
    if (!endpoint) return;

    if (provider.has_key) {
      try {
        const response = await testProvider.mutateAsync({
          providerId: provider.provider_id,
          endpoint,
        });
        applyTestResult(response.result);
        if (summarizeTest(response.result)) {
          showToast(`【${provider.name}】连接正常。`, "success");
        } else {
          showToast(response.result.message, "error");
        }
      } catch (error) {
        const message = errorMessage(error);
        setTestResult({ ok: false, msg: message });
        showToast(message, "error");
      }
      return;
    }

    const key = keyDraft.trim();
    if (!key) {
      setTestResult({ ok: false, msg: "请输入 API 密钥后再测试。" });
      return;
    }
    if (key.length < 8) {
      setTestResult({ ok: false, msg: "密钥长度异常，请检查后重试。" });
      return;
    }
    try {
      const response = await saveKey.mutateAsync({
        providerId: provider.provider_id,
        apiKey: key,
      });
      setKeyDraft("");
      applyTestResult(response.result);
      if (summarizeTest(response.result)) {
        showToast(`【${provider.name}】连接成功，已验证并保存。`, "success");
      } else {
        showToast(response.result.message, "error");
      }
    } catch (error) {
      const message = errorMessage(error);
      setTestResult({ ok: false, msg: message });
      showToast(message, "error");
    }
  };

  const handleRemoveKey = async () => {
    try {
      await removeKey.mutateAsync(provider.provider_id);
      setRemoveConfirm(false);
      setTestResult(null);
      showToast("已移除密钥。", "info");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleToggleModelSelection = async (
    modelId: string,
    displayName: string,
    selected: boolean,
  ) => {
    try {
      await updateProvider.mutateAsync({
        providerId: provider.provider_id,
        models: [{ model_id: modelId, is_selected: selected }],
      });
      showToast(
        selected
          ? `已勾选模型：${displayName}`
          : `已取消勾选：${displayName}`,
        selected ? "success" : "info",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleDeleteModel = async (modelId: string) => {
    try {
      await updateProvider.mutateAsync({
        providerId: provider.provider_id,
        models: [{ model_id: modelId, deleted: true }],
      });
      dropModelIssue(modelId);
      showToast("模型已删除。", "info");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleFetchRemoteModels = async () => {
    if (remoteOpen) {
      setRemoteOpen(false);
      return;
    }
    if (remoteModels && remoteModels.length > 0) {
      setRemoteOpen(true);
      return;
    }
    try {
      const response = await fetchRemoteModels.mutateAsync(
        provider.provider_id,
      );
      if (response.models.length === 0) {
        showToast("服务端未返回任何模型。", "info");
        return;
      }
      setRemoteModels(response.models);
      setRemoteModelKinds(response.model_kinds ?? {});
      setRemoteChecked(new Set());
      setRemoteOpen(true);
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleToggleRemoteModel = (modelId: string) => {
    setRemoteChecked((current) => {
      const next = new Set(current);
      if (next.has(modelId)) {
        next.delete(modelId);
      } else {
        next.add(modelId);
      }
      return next;
    });
  };

  const handleSelectAllRemote = () => {
    setRemoteChecked(
      new Set(
        (remoteModels ?? []).filter((modelId) => !isModelAdded(modelId)),
      ),
    );
  };

  const handleAddRemoteModels = async () => {
    if (remoteCheckedNew.length === 0) return;
    try {
      await updateProvider.mutateAsync({
        providerId: provider.provider_id,
        models: remoteCheckedNew.map((modelId) => ({
          model_id: modelId,
          display_name: modelId,
          enabled: true,
        })),
      });
      const added = remoteCheckedNew.length;
      setRemoteChecked(new Set());
      setRemoteOpen(false);
      showToast(`已添加 ${added} 个模型，请勾选后使用。`, "success");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const handleApplySuggestion = async (
    modelId: string,
    displayName: string,
    suggestion: string,
    wasSelected: boolean,
  ) => {
    const existingTarget =
      provider.models.find((model) => model.model_id === suggestion) ??
      provider.models.find(
        (model) =>
          modelMatchKey(model.model_id) === modelMatchKey(suggestion),
      );
    const targetId = existingTarget?.model_id ?? suggestion;
    const deltas: ModelDelta[] = [
      ...(existingTarget
        ? wasSelected
          ? [{ model_id: targetId, is_selected: true }]
          : []
        : [
            {
              model_id: targetId,
              display_name: targetId,
              enabled: true,
              is_selected: wasSelected,
            },
          ]),
      { model_id: modelId, deleted: true },
    ];
    try {
      await updateProvider.mutateAsync({
        providerId: provider.provider_id,
        models: deltas,
      });
      dropModelIssue(modelId);
      showToast(`已将 ${displayName} 修正为 ${targetId}。`, "success");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const endpointToggle = (
    <div className="flex items-center justify-between gap-2">
      <button
        type="button"
        onClick={() => setEndpointExpanded((value) => !value)}
        className="flex items-center gap-2 py-2 text-body font-semibold text-secondary"
      >
        <span>服务端点</span>
        <span className="flex items-center gap-1 text-caption font-normal text-muted">
          {endpointExpanded ? "收起" : "展开编辑"}
          <svg
            className={`h-3 w-3 transition-transform ${
              endpointExpanded ? "rotate-180" : ""
            }`}
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth="2"
              d="M19 9l-7 7-7-7"
            />
          </svg>
        </span>
      </button>
      {!provider.requires_key && (
        <button
          type="button"
          disabled={busy}
          onClick={() => void handleDetectOllama()}
          className="shrink-0 rounded-control bg-brand px-3 py-2 text-body font-medium text-[var(--text-on-solid)] transition-colors disabled:opacity-50"
        >
          {testProvider.isPending ? "检测中…" : "检测"}
        </button>
      )}
    </div>
  );

  const endpointInput = endpointExpanded ? (
    <input
      type="text"
      value={endpointValue}
      disabled={busy}
      onChange={(event) => {
        setEndpointValue(event.target.value);
        setTestResult(null);
      }}
      onBlur={() => void handleEndpointCommit()}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          event.currentTarget.blur();
        }
      }}
      className="w-full rounded-control bg-surface px-3 py-2 font-mono text-body text-primary focus:outline-none disabled:opacity-60"
    />
  ) : null;

  return (
    <div className="space-y-4">
      <button
        type="button"
        onClick={onBack}
        className="text-body font-medium text-brand"
      >
        ‹ 全部供应商
      </button>

      <div className="flex items-center gap-2.5">
        <ProviderIcon providerId={provider.provider_id} />
        <span className="text-title font-semibold text-primary">
          {provider.name}
        </span>
        <span
          className={`rounded-chip bg-subtle px-2 py-0.5 text-caption ${providerStatusClass(
            provider.status,
          )}`}
        >
          {providerStatusLabel(provider.status)}
        </span>
      </div>

      {provider.requires_key && (
        <div className="space-y-2">
          <label className="block text-body font-semibold text-secondary">
            API 密钥
          </label>

          {provider.has_key ? (
            <>
              <div className="flex items-center gap-2">
                <div className="flex min-w-0 flex-1 items-center gap-3 rounded-control bg-surface px-3 py-2">
                  <span className="tracking-[2px] text-body text-muted">
                    ••••••••••••••••
                  </span>
                  <span
                    className={`truncate text-caption ${savedKeyStatusClass(
                      provider,
                    )}`}
                  >
                    {savedKeyStatusLabel(provider)}
                  </span>
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handlePrimaryKeyAction()}
                  className="shrink-0 rounded-control bg-brand px-3 py-2 text-body font-medium text-[var(--text-on-solid)] transition-colors disabled:opacity-50"
                >
                  {testProvider.isPending ? "测试中…" : "测试"}
                </button>
              </div>

              {removeConfirm ? (
                <div className="flex items-center gap-2 text-caption">
                  <span className="text-danger">
                    确认移除本机保存的密钥？
                  </span>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleRemoveKey()}
                    className="rounded-chip bg-[var(--status-danger-soft)] px-2.5 py-1 font-medium text-danger transition-colors hover:bg-[var(--status-danger-soft-hover)] disabled:opacity-50"
                  >
                    确认移除
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setRemoveConfirm(false)}
                    className="rounded-chip bg-subtle px-2.5 py-1 font-medium text-secondary transition-colors hover:bg-[var(--bg-canvas)] disabled:opacity-50"
                  >
                    取消
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setRemoveConfirm(true)}
                  className="text-caption font-medium text-danger hover:underline disabled:opacity-50"
                >
                  移除密钥…
                </button>
              )}
            </>
          ) : (
            <>
              <div className="flex items-center gap-2">
                <input
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  value={keyDraft}
                  disabled={busy}
                  onChange={(event) => {
                    setKeyDraft(event.target.value);
                    setTestResult(null);
                  }}
                  placeholder="输入 API 密钥…"
                  className="min-w-0 flex-1 rounded-control bg-surface px-3 py-2 text-body text-primary focus:outline-none disabled:opacity-60"
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handlePrimaryKeyAction()}
                  className="shrink-0 rounded-control bg-brand px-3 py-2 text-body font-medium text-[var(--text-on-solid)] transition-colors disabled:opacity-50"
                >
                  {saveKey.isPending ? "测试中…" : "测试"}
                </button>
              </div>
              <p className="text-caption text-muted">
                还没有密钥？在{" "}
                <a
                  href={provider.apply_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-brand hover:underline"
                >
                  {provider.apply_text}
                </a>{" "}
                创建一个 ↗ —— 大约一分钟。
              </p>
            </>
          )}

          {testResult && (
            <p
              className={`text-caption ${
                testResult.ok ? "text-verified" : "text-danger"
              }`}
            >
              {testResult.msg}
            </p>
          )}
        </div>
      )}

      {provider.requires_key ? (
        <div className="space-y-2">
          {endpointToggle}
          {endpointInput}
        </div>
      ) : (
        <div className="space-y-2">
          {endpointToggle}
          {endpointInput}
          {testResult && (
            <p
              className={`text-caption ${
                testResult.ok ? "text-verified" : "text-danger"
              }`}
            >
              {testResult.msg}
            </p>
          )}
          <p className="text-caption text-muted">
            无需 API 密钥 —— Ollama 在本机运行模型。{" "}
            <a
              href={provider.apply_url}
              target="_blank"
              rel="noreferrer"
              className="text-brand hover:underline"
            >
              {provider.apply_text} ↗
            </a>
          </p>
        </div>
      )}

      <div className="space-y-2.5 pt-1">
        <div className="flex items-center justify-between gap-3">
          <h4 className="text-body font-semibold text-secondary">模型</h4>
          <button
            type="button"
            disabled={busy || (provider.requires_key && !provider.has_key)}
            title={
              provider.requires_key && !provider.has_key
                ? "请先保存 API 密钥"
                : undefined
            }
            onClick={() => void handleFetchRemoteModels()}
            className="shrink-0 py-0.5 text-caption font-medium text-brand hover:underline disabled:opacity-50"
          >
            {fetchRemoteModels.isPending
              ? "获取中…"
              : remoteOpen
                ? "收起服务端模型"
                : "获取可用模型"}
          </button>
        </div>

        {remoteOpen && remoteModels && (
          <div className="space-y-2 rounded-control bg-surface p-3">
            <div className="max-h-56 space-y-0.5 overflow-y-auto">
              {remoteModels.map((modelId) => {
                const added = isModelAdded(modelId);
                return (
                  <label
                    key={modelId}
                    className="flex cursor-pointer items-center gap-2.5 rounded-control px-1 py-1.5 hover:bg-[var(--bg-subtle)]"
                  >
                    <input
                      type="checkbox"
                      checked={added || remoteChecked.has(modelId)}
                      disabled={added || busy}
                      onChange={() => handleToggleRemoteModel(modelId)}
                      className="h-4 w-4 shrink-0 cursor-pointer accent-[var(--color-brand)] disabled:opacity-50"
                    />
                    <span
                      className={`min-w-0 truncate font-mono text-body ${
                        added ? "text-muted" : "text-primary"
                      }`}
                    >
                      {modelId}
                    </span>
                    {remoteModelKinds[modelId] === "EMBEDDING" && (
                      <span className="shrink-0 rounded-chip bg-subtle px-1.5 py-0.5 text-caption text-muted">
                        向量
                      </span>
                    )}
                    {added && (
                      <span className="shrink-0 text-caption text-muted">
                        已添加
                      </span>
                    )}
                  </label>
                );
              })}
            </div>
            <div className="flex items-center justify-between gap-2 pt-1">
              <button
                type="button"
                disabled={busy}
                onClick={handleSelectAllRemote}
                className="text-caption font-medium text-brand hover:underline disabled:opacity-50"
              >
                全选未添加
              </button>
              <button
                type="button"
                disabled={busy || remoteCheckedNew.length === 0}
                onClick={() => void handleAddRemoteModels()}
                className="rounded-control bg-brand px-3 py-2 text-body font-medium text-[var(--text-on-solid)] transition-colors disabled:opacity-50"
              >
                添加所选（{remoteCheckedNew.length}）
              </button>
            </div>
          </div>
        )}

        <div className="space-y-1.5">
          {provider.models.length === 0 && (
            <p className="py-1 text-caption text-muted">
              暂无模型，请点击「获取可用模型」添加。
            </p>
          )}
          {provider.models.map((model) => {
            const issue = issues.find(
              (item) => item.model_id === model.model_id,
            );
            const suggestion = issue?.suggestion ?? null;
            const isEmbedding = model.model_kind === "EMBEDDING";
            return (
              <div
                key={model.model_id}
                className="flex items-start justify-between gap-2 rounded-control py-2 transition-colors hover:bg-[var(--bg-subtle)]"
              >
                <div className="flex min-w-0 items-start gap-2.5">
                  {isEmbedding ? (
                    <span
                      aria-hidden="true"
                      className="mt-0.5 h-4 w-4 shrink-0"
                    />
                  ) : (
                    <input
                      type="checkbox"
                      checked={model.is_selected}
                      disabled={busy}
                      onChange={(event) =>
                        void handleToggleModelSelection(
                          model.model_id,
                          model.display_name,
                          event.target.checked,
                        )
                      }
                      aria-label={`在输入框模型选择器中显示 ${model.display_name}`}
                      className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer accent-[var(--color-brand)] disabled:opacity-50"
                    />
                  )}
                  <div className="min-w-0">
                    <p className="flex min-w-0 items-center gap-1.5 text-body font-medium text-primary">
                      <span className="truncate">{model.display_name}</span>
                      {isEmbedding && (
                        <span className="shrink-0 rounded-chip bg-subtle px-1.5 py-0.5 text-caption font-normal text-muted">
                          向量
                        </span>
                      )}
                    </p>
                    {issue && (
                      <p className="text-caption text-danger">
                        服务端模型列表无此名称
                        {suggestion ? (
                          <>
                            {" · "}
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void handleApplySuggestion(
                                  model.model_id,
                                  model.display_name,
                                  suggestion,
                                  model.is_selected,
                                )
                              }
                              className="font-medium underline underline-offset-2 hover:no-underline disabled:opacity-50"
                            >
                              改为 {suggestion}
                            </button>
                          </>
                        ) : (
                          <span>：{model.model_id}</span>
                        )}
                      </p>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  title="删除此模型"
                  disabled={busy}
                  onClick={() => void handleDeleteModel(model.model_id)}
                  className="shrink-0 text-caption text-muted transition-colors hover:text-danger disabled:opacity-50"
                >
                  ✕
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
