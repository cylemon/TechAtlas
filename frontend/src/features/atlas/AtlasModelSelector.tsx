import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { ProviderIcon } from "../../components/ProviderIcon";
import type { AvailableModel } from "../../lib/types";

interface AtlasModelSelectorProps {
  available: AvailableModel[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
  onOpenSettings: () => void;
}

export function AtlasModelSelector({
  available,
  selectedKey,
  onSelect,
  onOpenSettings,
}: AtlasModelSelectorProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [menuPosition, setMenuPosition] = useState<{
    top: number;
    right: number;
    maxWidth: number;
    maxHeight: number;
  } | null>(null);

  const updateMenuPosition = () => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const gap = 8;
    const viewportPadding = 8;
    setMenuPosition({
      top: rect.bottom + gap,
      right: Math.max(viewportPadding, window.innerWidth - rect.right),
      maxWidth: Math.min(
        320,
        Math.max(160, window.innerWidth - viewportPadding * 2),
      ),
      maxHeight: Math.max(
        80,
        window.innerHeight - rect.bottom - gap - viewportPadding,
      ),
    });
  };

  const current =
    available.find(
      (model) => `${model.provider_id}:${model.model_id}` === selectedKey,
    ) ??
    available.find((model) => model.is_startup_default) ??
    available[0] ??
    null;

  useLayoutEffect(() => {
    if (!open) return;
    updateMenuPosition();
    const handleResize = () => updateMenuPosition();
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (
        rootRef.current?.contains(target) ||
        menuRef.current?.contains(target)
      ) {
        return;
      }
      setOpen(false);
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  return (
    <div className="relative" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((value) => !value)}
        title="切换对话模型"
        className="flex max-w-[180px] shrink-0 items-center gap-1 rounded-pill px-2.5 py-1.5 text-caption font-medium text-secondary transition-colors hover:bg-surface hover:text-primary"
      >
        <span className="truncate">
          {current ? current.display_name.toLowerCase() : "未配置模型"}
        </span>
        <svg
          className="h-3 w-3 shrink-0 opacity-70"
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
      </button>

      {open &&
        menuPosition &&
        createPortal(
          <div
            ref={menuRef}
            style={{
              top: menuPosition.top,
              right: menuPosition.right,
              maxWidth: menuPosition.maxWidth,
              maxHeight: menuPosition.maxHeight,
            }}
            className="fixed z-[10001] w-max overflow-y-auto rounded-panel bg-surface p-1.5 text-body shadow-float"
          >
          {available.length === 0 ? (
            <div className="space-y-1.5">
              <p className="px-2.5 py-2 text-caption text-muted">
                尚未勾选可用模型。
              </p>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onOpenSettings();
                }}
                className="w-full rounded-control bg-subtle px-2.5 py-2 text-left text-body font-medium text-primary transition-colors hover:bg-[var(--bg-canvas)]"
              >
                前往系统设置配置模型
              </button>
            </div>
          ) : (
            <>
              {available.map((model) => {
                const key = `${model.provider_id}:${model.model_id}`;
                const selected = key === selectedKey;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => {
                      onSelect(key);
                      setOpen(false);
                    }}
                    className={`flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left transition-colors ${
                      selected
                        ? "bg-subtle font-semibold text-primary"
                        : "text-secondary hover:bg-[var(--bg-subtle)]"
                    }`}
                  >
                    <ProviderIcon providerId={model.provider_id} small />
                    <span className="truncate text-caption">
                      {model.display_name.toLowerCase()}
                    </span>
                  </button>
                );
              })}
            </>
          )}
          </div>,
          document.body,
        )}
    </div>
  );
}
