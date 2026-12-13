import { useMemo, useState } from "react";

import { useProviders } from "../providers/queries";
import { EmbeddingModelCard } from "./EmbeddingModelCard";
import { ProviderCatalog } from "./ProviderCatalog";
import { ProviderDetail } from "./ProviderDetail";
import { StartupDefaultBoard } from "./StartupDefaultBoard";

export function ModelsKeysTab() {
  const providersQuery = useProviders();
  const [selectedProviderId, setSelectedProviderId] = useState<string | null>(
    null,
  );

  const snapshot = providersQuery.data;
  const selectedProvider = useMemo(
    () =>
      snapshot?.providers.find(
        (provider) => provider.provider_id === selectedProviderId,
      ) ?? null,
    [snapshot?.providers, selectedProviderId],
  );

  if (providersQuery.isLoading) {
    return (
      <p className="py-8 text-body text-secondary">正在加载供应商配置…</p>
    );
  }

  if (providersQuery.isError || !snapshot) {
    return (
      <div className="space-y-2 py-8">
        <p className="text-body text-danger">
          {providersQuery.error instanceof Error
            ? providersQuery.error.message
            : "加载供应商配置失败。"}
        </p>
        <button
          type="button"
          onClick={() => void providersQuery.refetch()}
          className="text-body font-medium text-brand hover:underline"
        >
          重试
        </button>
      </div>
    );
  }

  return (
    <div className="atlas-square-cards space-y-6">
      {selectedProvider ? (
        <ProviderDetail
          provider={selectedProvider}
          onBack={() => setSelectedProviderId(null)}
        />
      ) : (
        <>
          <section className="space-y-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h4 className="text-body font-bold text-primary">模型供应商</h4>
              <span className="text-caption text-muted">
                点击卡片配置 API 密钥、服务端点与可用模型
              </span>
            </div>
            <ProviderCatalog
              providers={snapshot.providers}
              onSelect={setSelectedProviderId}
            />
          </section>
          <section className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-2">
            <StartupDefaultBoard
              availableModels={snapshot.available_models}
            />
            <EmbeddingModelCard providers={snapshot.providers} />
          </section>
        </>
      )}
    </div>
  );
}
