import { ProviderIcon } from "../../components/ProviderIcon";
import { useToast } from "../../components/Toast";
import type { AvailableModel } from "../../lib/types";
import {
  useSetStartupDefault,
  useUpdateProvider,
} from "../providers/queries";

interface StartupDefaultBoardProps {
  availableModels: AvailableModel[];
}

export function StartupDefaultBoard({
  availableModels,
}: StartupDefaultBoardProps) {
  const setStartupDefault = useSetStartupDefault();
  const updateProvider = useUpdateProvider();
  const { showToast } = useToast();

  const busy = setStartupDefault.isPending || updateProvider.isPending;

  const handleSetDefault = async (model: AvailableModel) => {
    try {
      await setStartupDefault.mutateAsync({
        providerId: model.provider_id,
        modelId: model.model_id,
      });
      showToast(`已设为默认模型：${model.display_name}（下次启动生效）`, "success");
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "设置默认模型失败。",
        "error",
      );
    }
  };

  const handleRemoveFromSelector = async (model: AvailableModel) => {
    try {
      await updateProvider.mutateAsync({
        providerId: model.provider_id,
        models: [{ model_id: model.model_id, is_selected: false }],
      });
      showToast(`已从输入框模型选择器中移除：${model.display_name}`, "info");
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "取消勾选失败。",
        "error",
      );
    }
  };

  return (
    <div className="atlas-card flex h-full flex-col justify-between p-5">
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-2 border-b border-[var(--border-default)]/70 pb-3">
          <div>
            <h4 className="text-body font-bold text-primary">
              语言模型（Chat）
            </h4>
            <p className="mt-0.5 text-caption text-muted">
              管理悬浮球输入框模型选择器与默认模型
            </p>
          </div>
          <span className="rounded-pill border border-[var(--border-default)] bg-canvas px-2 py-0.5 font-mono text-caption text-muted">
            {availableModels.length} 可用
          </span>
        </div>
        {availableModels.length === 0 ? (
          <p className="rounded-control border border-dashed border-[var(--border-default)] bg-canvas p-4 text-caption text-muted">
            暂无已勾选的可用模型，请先在上方供应商详情中勾选要显示的模型。
          </p>
        ) : (
          <div className="divide-y divide-[var(--border-default)]/60">
            {availableModels.map((model) => (
              <div
                key={`${model.provider_id}:${model.model_id}`}
                data-testid={`startup-model-${model.provider_id}-${model.model_id}`}
                className="flex items-center justify-between gap-3 py-2.5 first:pt-1 last:pb-1"
              >
                <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5">
                  <input
                    type="checkbox"
                    checked
                    disabled={busy}
                    onChange={() => void handleRemoveFromSelector(model)}
                    aria-label={`从输入框模型选择器中移除 ${model.provider_name} ${model.display_name}`}
                    className="h-4 w-4 shrink-0 cursor-pointer accent-[var(--color-brand)] disabled:opacity-50"
                  />
                  <ProviderIcon providerId={model.provider_id} small />
                  <span className="truncate text-body font-medium text-primary">
                    {model.display_name}
                  </span>
                </label>
                <div className="flex shrink-0 items-center gap-2">
                  {model.is_startup_default ? (
                    <span className="rounded-pill border border-[var(--color-brand)]/35 bg-[var(--color-brand)]/10 px-2.5 py-0.5 text-caption font-semibold text-brand">
                      默认
                    </span>
                  ) : (
                    <button
                      type="button"
                      aria-label={`将 ${model.display_name} 设为默认模型`}
                      disabled={busy}
                      onClick={() => void handleSetDefault(model)}
                      className="rounded-control px-2 py-0.5 text-caption font-medium text-muted transition-colors hover:bg-subtle hover:text-brand disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      设为默认
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
