import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

import type { GraphSearchItem } from "../../lib/types";
import {
  entityTypeLabel,
  shouldShowAiInferred,
} from "./graphLabels";
import { useGraphSearch } from "./queries";

function resultTypeLabel(item: GraphSearchItem): string {
  return entityTypeLabel(item.entity_type, item.custom_label);
}

function ErrorIcon() {
  return (
    <svg
      className="h-4 w-4 shrink-0 text-danger"
      fill="none"
      stroke="currentColor"
      viewBox="0 0 24 24"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v5" />
      <path d="M12 16h.01" />
    </svg>
  );
}

export function GraphSearch({
  domainId,
  onSelectEntity,
}: {
  domainId: string | null;
  onSelectEntity: (entityId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setQuery("");
    setDebouncedQuery("");
    setOpen(false);
    setActiveIndex(0);
  }, [domainId]);

  useEffect(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      setDebouncedQuery("");
      return;
    }
    const timer = window.setTimeout(() => {
      setDebouncedQuery(trimmed);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (
        wrapperRef.current &&
        !wrapperRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    window.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  const searchQuery = useGraphSearch(domainId, debouncedQuery);
  const settled = debouncedQuery === query.trim();
  const data = searchQuery.data;
  const items =
    settled &&
    data &&
    !searchQuery.isPlaceholderData &&
    !searchQuery.isError
      ? data.items
      : [];
  const searching = settled
    ? searchQuery.isFetching
    : query.trim().length > 0;

  useEffect(() => {
    setActiveIndex(0);
  }, [debouncedQuery]);

  useEffect(() => {
    if (items.length === 0) {
      setActiveIndex(0);
    } else if (activeIndex >= items.length) {
      setActiveIndex(items.length - 1);
    }
  }, [activeIndex, items.length]);

  const showDropdown =
    open && query.trim().length > 0 && domainId !== null;

  const selectItem = (item: GraphSearchItem) => {
    onSelectEntity(item.entity_id);
    setOpen(false);
    inputRef.current?.blur();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!showDropdown) {
        setOpen(true);
        setActiveIndex(0);
        return;
      }
      if (items.length > 0) {
        setActiveIndex((index) => (index + 1) % items.length);
      }
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!showDropdown) {
        setOpen(true);
        return;
      }
      if (items.length > 0) {
        setActiveIndex(
          (index) => (index - 1 + items.length) % items.length,
        );
      }
      return;
    }
    if (event.key === "Enter" && showDropdown && items.length > 0) {
      event.preventDefault();
      const item = items[Math.min(activeIndex, items.length - 1)];
      if (item) selectItem(item);
    }
  };

  const showNote =
    settled &&
    data !== undefined &&
    !searchQuery.isPlaceholderData &&
    !searchQuery.isError &&
    (data.note !== null || data.truncated);

  return (
    <div
      ref={wrapperRef}
      className="relative w-full max-w-[26rem]"
    >
      <div className="relative">
        <svg
          className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--status-verified)]"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
          strokeWidth={2}
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="11" cy="11" r="7" />
          <path d="M20 20l-3.5-3.5" />
        </svg>
        <input
          ref={inputRef}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(event.target.value.trim().length > 0);
          }}
          onFocus={() => {
            if (query.trim().length > 0) setOpen(true);
          }}
          onKeyDown={handleKeyDown}
          placeholder="搜索实体名称或语义…"
          aria-label="搜索图谱实体"
          role="combobox"
          aria-autocomplete="list"
          aria-haspopup="listbox"
          aria-expanded={showDropdown}
          aria-controls="graph-search-results"
          aria-activedescendant={
            showDropdown && items[activeIndex]
              ? `graph-search-${items[activeIndex].entity_id}`
              : undefined
          }
          maxLength={500}
          className="h-10 w-full rounded-pill bg-surface pl-9 pr-10 text-body text-primary placeholder:text-muted focus:outline-none focus:ring-1 focus:ring-[var(--border-default)]"
        />
        {query ? (
          <button
            type="button"
            onClick={() => {
              setQuery("");
              setOpen(false);
              inputRef.current?.focus();
            }}
            aria-label="清空搜索"
            className="absolute right-2 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-pill text-muted transition-colors hover:bg-subtle hover:text-primary"
          >
            <svg
              className="h-3.5 w-3.5"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
              strokeWidth={2}
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        ) : null}
      </div>

      {showDropdown ? (
        <div
          id="graph-search-results"
          role="listbox"
          aria-label="图谱实体搜索结果"
          className="absolute left-0 right-0 top-full mt-2 max-h-80 overflow-y-auto rounded-panel bg-surface p-1.5"
        >
          {showNote ? (
            <p className="border-b border-[var(--bg-subtle)] px-2.5 py-2 text-caption text-secondary">
              {data.note ? `${data.note} ` : ""}
              {data.truncated ? "结果较多，仅显示前几项。" : ""}
            </p>
          ) : null}

          {searching ? (
            <p className="px-2.5 py-2 text-caption text-muted">
              检索中…
            </p>
          ) : null}

          {!searching && searchQuery.isError ? (
            <p className="flex items-start gap-1.5 px-2.5 py-2 text-caption text-danger">
              <ErrorIcon />
              <span>
                搜索失败，请稍后重试。
                {searchQuery.error instanceof Error
                  ? ` ${searchQuery.error.message}`
                  : ""}
              </span>
            </p>
          ) : null}

          {!searching &&
          !searchQuery.isError &&
          settled &&
          data &&
          !searchQuery.isPlaceholderData &&
          items.length === 0 ? (
            <p className="px-2.5 py-2 text-caption text-muted">
              未找到匹配实体。可尝试实体名称或别名。
            </p>
          ) : null}

          {items.map((item, index) => (
            <button
              key={item.entity_id}
              id={`graph-search-${item.entity_id}`}
              type="button"
              role="option"
              aria-selected={index === activeIndex}
              onMouseEnter={() => setActiveIndex(index)}
              onClick={() => selectItem(item)}
              className={`flex w-full items-start gap-2 rounded-control px-2.5 py-2 text-left transition-colors ${
                index === activeIndex
                  ? "bg-subtle"
                  : "hover:bg-subtle"
              }`}
            >
              <span className="min-w-0 flex-1">
                <span className="flex min-w-0 items-center gap-2">
                  <span className="truncate text-body font-medium text-primary">
                    {item.name}
                  </span>
                  <span
                    className={`shrink-0 rounded-chip px-1.5 py-0.5 text-caption font-medium ${
                      item.match_type === "vector"
                        ? "text-brand"
                        : "text-muted"
                    }`}
                  >
                    {item.match_type === "vector"
                      ? `语义 ${Math.round(item.similarity_score * 100)}%`
                      : "名称"}
                  </span>
                </span>
                <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-caption text-muted">
                  <span>{resultTypeLabel(item)}</span>
                  {shouldShowAiInferred(
                    item.is_inferred,
                    item.proposed_by,
                  ) ? (
                    <span className="text-[var(--status-inferred)]">
                      AI 推断
                    </span>
                  ) : null}
                  {item.is_orphan ? <span>孤岛</span> : null}
                </span>
              </span>
              <span className="shrink-0 pt-0.5 text-caption text-muted">
                {item.degree} 关系
              </span>
            </button>
          ))}

          {items.length > 0 ? (
            <p className="border-t border-[var(--bg-subtle)] px-2.5 pt-2 pb-1 text-caption text-muted">
              ↑↓ 选择 · Enter 定位 · Esc 关闭
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
