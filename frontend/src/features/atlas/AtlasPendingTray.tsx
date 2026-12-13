import type { AtlasPendingAction } from "../../lib/types";
import { atlasActionTitle } from "./atlasLabels";

function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function AtlasPendingTray({
  items,
  total,
  onClose,
  onOpen,
}: {
  items: AtlasPendingAction[];
  total: number;
  onClose: () => void;
  onOpen: (item: AtlasPendingAction) => void;
}) {
  return (
    <div
      role="dialog"
      aria-label="待确认动作"
      className="absolute right-3 top-12 z-40 w-80 max-w-[calc(100%-24px)] overflow-hidden rounded-panel bg-surface shadow-float"
    >
      <div className="flex items-center justify-between border-b border-[var(--border-default)] px-3 py-2">
        <span className="text-caption font-semibold text-primary">
          待确认动作（{total}）
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭待确认动作列表"
          className="flex h-6 w-6 items-center justify-center rounded-control text-muted transition-colors hover:bg-subtle hover:text-primary"
        >
          ✕
        </button>
      </div>
      <div className="max-h-72 overflow-y-auto p-1.5">
        {items.length === 0 ? (
          <p className="px-2 py-3 text-caption text-muted">
            暂无待确认动作。
          </p>
        ) : (
          items.map((item) => (
            <button
              key={item.action_id}
              type="button"
              onClick={() => onOpen(item)}
              className="w-full rounded-control px-2.5 py-2 text-left transition-colors hover:bg-subtle"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-caption font-semibold text-primary">
                  {atlasActionTitle(item.action_type)}
                </span>
                <span className="shrink-0 text-caption text-muted">
                  {formatTime(item.created_at)}
                </span>
              </div>
              <p className="mt-0.5 line-clamp-2 text-caption leading-relaxed text-secondary">
                {item.summary || "等待确认"}
              </p>
              <p className="mt-0.5 truncate text-caption text-muted">
                会话：{item.session_title}
              </p>
            </button>
          ))
        )}
      </div>
      {total > items.length ? (
        <p className="px-3 py-2 text-caption text-muted">
          仅显示前 {items.length} 个，共 {total} 个。
        </p>
      ) : null}
    </div>
  );
}
