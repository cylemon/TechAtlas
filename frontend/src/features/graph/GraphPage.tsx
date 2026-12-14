import { useEffect, useMemo, useRef, useState } from "react";

import { useToast } from "../../components/Toast";
import { useDomains } from "../domains/queries";
import { GraphCanvas, type GraphFocusRequest } from "./GraphCanvas";
import { GraphRelinkButton } from "./GraphRelinkButton";
import { GraphSearch } from "./GraphSearch";
import { InspectorDrawer } from "./InspectorDrawer";
import { ENTITY_TYPE_LABELS } from "./graphLabels";
import type { GraphPosition } from "./graphLayout";
import {
  useEntityDetail,
  useGraph,
  useGraphPositions,
  useRelationDetail,
  useSaveGraphPositions,
} from "./queries";

const ENTITY_LEGEND = [
  { label: "领域根节点", color: "var(--entity-domain-fill)" },
  { label: ENTITY_TYPE_LABELS.CONCEPT, color: "var(--entity-concept-fill)" },
  {
    label: ENTITY_TYPE_LABELS.TECHNIQUE,
    color: "var(--entity-technique-fill)",
  },
  { label: ENTITY_TYPE_LABELS.TOOL, color: "var(--entity-tool-fill)" },
  {
    label: ENTITY_TYPE_LABELS.APPLICATION,
    color: "var(--entity-application-fill)",
  },
  {
    label: ENTITY_TYPE_LABELS.BENCHMARK,
    color: "var(--entity-benchmark-fill)",
  },
  {
    label: ENTITY_TYPE_LABELS.CUSTOM_ENTITY,
    color: "var(--entity-custom-fill)",
  },
];

function ChevronDown({ open }: { open: boolean }) {
  return (
    <svg
      className={`h-3.5 w-3.5 shrink-0 text-muted transition-transform ${
        open ? "rotate-180" : ""
      }`}
      fill="none"
      stroke="currentColor"
      viewBox="0 0 24 24"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}

function CheckIcon({ color }: { color?: string | null }) {
  return (
    <svg
      className={`h-4 w-4 shrink-0 ${color ? "" : "text-brand"}`}
      style={color ? { color } : undefined}
      fill="none"
      stroke="currentColor"
      viewBox="0 0 24 24"
      strokeWidth={2.4}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <polyline points="4 12.5 9.5 18 20 6.5" />
    </svg>
  );
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "加载失败，请重试。";
}

export function GraphPage({
  onOpenDomains,
  onActiveDomainChange,
}: {
  onOpenDomains?: () => void;
  onActiveDomainChange?: (domain: {
    id: string;
    name: string;
  } | null) => void;
}) {
  const domainsQuery = useDomains({ live: true });
  const [selectedDomainId, setSelectedDomainId] = useState<string | null>(
    null,
  );
  const [menuOpen, setMenuOpen] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(
    null,
  );
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(
    null,
  );
  const [showSuperseded, setShowSuperseded] = useState(false);
  const [focusRequest, setFocusRequest] =
    useState<GraphFocusRequest | null>(null);
  const selectorRef = useRef<HTMLDivElement>(null);
  const saveQueueRef = useRef<Promise<void>>(Promise.resolve());
  const focusNonceRef = useRef(0);
  const seenNodeIdsRef = useRef<Set<string>>(new Set());
  const seenEdgeIdsRef = useRef<Set<string>>(new Set());

  const allDomains = useMemo(
    () => domainsQuery.data?.items ?? [],
    [domainsQuery.data],
  );
  // Deactivated domains keep their graph in the database but are hidden from
  // the canvas switcher until they are re-enabled.
  const selectableDomains = useMemo(
    () => allDomains.filter((domain) => domain.is_active),
    [allDomains],
  );
  const activeDomain =
    selectableDomains.find(
      (domain) => domain.id === selectedDomainId,
    ) ??
    selectableDomains[0] ??
    null;
  const domainId = activeDomain?.id ?? null;
  const { showToast } = useToast();
  const positionsQuery = useGraphPositions(domainId);
  const savePositionsMutation = useSaveGraphPositions();
  const storedPositions = useMemo(
    () => ({
      ready:
        domainId === null ||
        positionsQuery.isSuccess ||
        positionsQuery.isError,
      positions: positionsQuery.data?.positions ?? {},
    }),
    [
      domainId,
      positionsQuery.data,
      positionsQuery.isError,
      positionsQuery.isSuccess,
    ],
  );
  const saveNodePositions = (positions: Record<string, GraphPosition>) => {
    if (domainId === null) return;
    const targetDomainId = domainId;
    // Serialize saves so quick successive drags cannot land out of order and
    // overwrite the newest arrangement with an older snapshot.
    saveQueueRef.current = saveQueueRef.current
      .catch(() => undefined)
      .then(async () => {
        try {
          await savePositionsMutation.mutateAsync({
            domainId: targetDomainId,
            positions,
          });
        } catch {
          showToast(
            "节点位置保存失败，已暂存在本地。",
            "error",
          );
        }
      });
  };

  useEffect(() => {
    onActiveDomainChange?.(
      activeDomain
        ? { id: activeDomain.id, name: activeDomain.name }
        : null,
    );
  }, [
    activeDomain?.id,
    activeDomain?.name,
    onActiveDomainChange,
  ]);

  useEffect(() => {
    if (
      selectedDomainId !== null &&
      !selectableDomains.some(
        (domain) => domain.id === selectedDomainId,
      )
    ) {
      setSelectedDomainId(selectableDomains[0]?.id ?? null);
    }
  }, [selectableDomains, selectedDomainId]);

  const graphQuery = useGraph(domainId, showSuperseded);
  const entityQuery = useEntityDetail(selectedNodeId);
  const relationQuery = useRelationDetail(selectedEdgeId);
  const graphData = graphQuery.data;

  useEffect(() => {
    setSelectedNodeId(null);
    setSelectedEdgeId(null);
    setFocusRequest(null);
    setMenuOpen(false);
  }, [domainId]);

  useEffect(() => {
    if (!graphData) return;
    const nodeIds = new Set(graphData.nodes.map((node) => node.id));
    const edgeIds = new Set(graphData.edges.map((edge) => edge.id));
    if (
      selectedNodeId &&
      seenNodeIdsRef.current.has(selectedNodeId) &&
      !nodeIds.has(selectedNodeId)
    ) {
      setSelectedNodeId(null);
      setFocusRequest(null);
    }
    if (
      selectedEdgeId &&
      seenEdgeIdsRef.current.has(selectedEdgeId) &&
      !edgeIds.has(selectedEdgeId)
    ) {
      setSelectedEdgeId(null);
    }
    seenNodeIdsRef.current = nodeIds;
    seenEdgeIdsRef.current = edgeIds;
  }, [graphData, selectedEdgeId, selectedNodeId]);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (
        selectorRef.current &&
        !selectorRef.current.contains(event.target as Node)
      ) {
        setMenuOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  const selectNode = (entityId: string) => {
    setSelectedEdgeId(null);
    setSelectedNodeId(entityId);
    setFocusRequest(null);
  };

  const focusSearchResult = (entityId: string) => {
    setSelectedEdgeId(null);
    setSelectedNodeId(entityId);
    focusNonceRef.current += 1;
    setFocusRequest({
      nodeId: entityId,
      nonce: focusNonceRef.current,
    });
    if (
      graphData !== undefined &&
      !graphData.nodes.some((node) => node.id === entityId)
    ) {
      void graphQuery.refetch();
    }
  };

  const selectRelation = (relationId: string) => {
    setSelectedNodeId(null);
    setSelectedEdgeId(relationId);
    setFocusRequest(null);
  };

  const closeDrawer = () => {
    setSelectedNodeId(null);
    setSelectedEdgeId(null);
    setFocusRequest(null);
  };

  const domainLoading = domainsQuery.isLoading;
  const domainError = domainsQuery.isError;
  const hasAnyDomains = allDomains.length > 0;
  const noDomains =
    !domainLoading &&
    !domainError &&
    selectableDomains.length === 0;
  const pausedOnly = noDomains && hasAnyDomains;
  const graphLoading =
    domainId !== null && graphQuery.isLoading && !graphData;
  const graphError = domainId !== null && graphQuery.isError;
  const noNodes =
    graphData !== undefined &&
    graphData.nodes.length === 0 &&
    !graphLoading;

  const detailLoading = selectedNodeId
    ? entityQuery.isLoading
    : selectedEdgeId
      ? relationQuery.isLoading
      : false;
  const detailError = selectedNodeId
    ? entityQuery.isError
      ? errorMessage(entityQuery.error)
      : null
    : selectedEdgeId
      ? relationQuery.isError
        ? errorMessage(relationQuery.error)
        : null
      : null;

  return (
    <div className="relative h-full w-full overflow-hidden bg-canvas">
      <GraphCanvas
        nodes={graphData?.nodes ?? []}
        edges={graphData?.edges ?? []}
        storageKey={
          domainId
            ? `techatlas.graph.viewport.${domainId}`
            : "techatlas.graph.viewport"
        }
        selectedNodeId={selectedNodeId}
        selectedEdgeId={selectedEdgeId}
        focusRequest={focusRequest}
        storedPositions={storedPositions}
        onSavePositions={saveNodePositions}
        onSelectNode={selectNode}
        onSelectEdge={selectRelation}
        onClearSelection={closeDrawer}
      />

      {/* One aligned row: domain switcher, search and relink share a height. */}
      <div className="pointer-events-none absolute left-4 right-4 top-4 z-30 flex items-center gap-3">
        {!domainLoading &&
        !domainError &&
        selectableDomains.length > 0 ? (
          <div
            ref={selectorRef}
            className="pointer-events-auto relative z-30 flex min-w-0 shrink items-center"
          >
            <button
              type="button"
              onClick={() => setMenuOpen((open) => !open)}
              aria-expanded={menuOpen}
              className="flex h-10 min-w-0 items-center gap-2 rounded-pill bg-surface px-3 text-body transition-colors hover:bg-subtle"
            >
              <span
                className="h-2 w-2 shrink-0 rounded-pill"
                style={{
                  backgroundColor:
                    activeDomain?.accent_color ??
                    "var(--color-brand)",
                }}
              />
              <span className="shrink-0 text-caption text-muted">
                领域切换:
              </span>
              <span className="min-w-0 max-w-56 truncate font-semibold text-primary">
                {activeDomain?.name ?? "选择领域"}
              </span>
              <ChevronDown open={menuOpen} />
            </button>
            {menuOpen ? (
              <div className="absolute left-0 top-full mt-2 max-h-80 w-80 overflow-y-auto rounded-panel bg-surface p-1.5">
                {selectableDomains.map((domain) => {
                  const selected = domain.id === activeDomain?.id;
                  return (
                    <button
                      key={domain.id}
                      type="button"
                      onClick={() => {
                        setSelectedDomainId(domain.id);
                        setMenuOpen(false);
                      }}
                      className={`flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left transition-colors ${
                        selected
                          ? "bg-subtle"
                          : "hover:bg-[var(--bg-subtle)]"
                      }`}
                    >
                      <span className="flex h-4 w-4 shrink-0 items-center justify-center">
                        {selected ? (
                          <CheckIcon color={domain.accent_color} />
                        ) : (
                          <span
                            className="h-2 w-2 rounded-pill"
                            style={{
                              backgroundColor:
                                domain.accent_color ??
                                "var(--color-brand)",
                            }}
                          />
                        )}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-body font-medium text-primary">
                          {domain.name}
                        </span>
                        <span className="block text-caption text-muted">
                          {domain.entity_count} 个实体
                        </span>
                      </span>
                    </button>
                  );
                })}
              </div>
            ) : null}
          </div>
        ) : null}

        {domainId !== null ? (
          <div className="pointer-events-auto relative z-20 flex min-w-0 flex-1 justify-center">
            <GraphSearch
              domainId={domainId}
              onSelectEntity={focusSearchResult}
            />
          </div>
        ) : null}

        {domainId !== null ? (
          <div className="pointer-events-auto relative z-30 shrink-0">
            <GraphRelinkButton domainId={domainId} />
          </div>
        ) : null}
      </div>

      <div className="pointer-events-none absolute bottom-4 left-4 z-10 max-w-[calc(100%-128px)] rounded-panel bg-surface p-3.5">
        <div className="pointer-events-auto flex flex-wrap items-center gap-x-4 gap-y-2">
          {ENTITY_LEGEND.map((item) => (
            <span
              key={item.label}
              className="flex items-center gap-1.5 text-caption text-secondary"
            >
              <span
                className="h-3.5 w-3.5 rounded"
                style={{ background: item.color }}
              />
              {item.label}
            </span>
          ))}
        </div>
        <div className="pointer-events-auto mt-2 flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-[var(--bg-subtle)] pt-2 text-caption text-secondary">
          <span className="flex items-center gap-2">
            <span className="flex items-center">
              <span className="h-0.5 w-5 bg-[var(--graph-edge)]" />
              <span className="-ml-1 text-[var(--graph-edge)]">►</span>
            </span>
            事实连边（实线）
          </span>
          <span className="flex items-center gap-2">
            <span className="flex items-center">
              <span className="w-5 border-t-2 border-dashed border-[var(--graph-edge)]" />
              <span className="-ml-1 text-[var(--graph-edge)]">►</span>
            </span>
            推断桥梁（虚线 · AI）
          </span>
          {showSuperseded ? (
            <span className="flex items-center gap-2 text-muted">
              <span className="w-5 border-t border-dotted border-[var(--graph-edge)] opacity-50" />
              已替代（淡显）
            </span>
          ) : null}
          {graphData && graphData.superseded_edge_count > 0 ? (
            <button
              type="button"
              role="switch"
              aria-checked={showSuperseded}
              onClick={() => setShowSuperseded((shown) => !shown)}
              className="pointer-events-auto flex items-center gap-2 rounded-chip border border-[var(--border-default)] px-2 py-0.5 font-medium text-secondary transition-colors hover:text-primary"
            >
              <span
                aria-hidden="true"
                className={`relative h-3.5 w-6 rounded-pill transition-colors ${
                  showSuperseded ? "bg-brand" : "bg-[var(--border-default)]"
                }`}
              >
                <span
                  className={`absolute top-0.5 h-2.5 w-2.5 rounded-pill bg-surface transition-all ${
                    showSuperseded ? "left-3" : "left-0.5"
                  }`}
                />
              </span>
              显示已替代关系
              <span className="font-mono text-muted">
                {graphData.superseded_edge_count}
              </span>
            </button>
          ) : null}
        </div>
      </div>

      {domainLoading ? (
        <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center">
          <span className="rounded-control bg-surface px-4 py-2 text-body text-secondary shadow-float">
            正在加载图谱…
          </span>
        </div>
      ) : null}

      {domainError ? (
        <div className="absolute inset-0 z-20 flex items-center justify-center p-6">
          <div className="max-w-md rounded-panel bg-surface p-6 text-center shadow-float">
            <p className="text-body font-semibold text-primary">
              加载领域失败
            </p>
            <p className="mt-1 text-caption text-danger">
              {errorMessage(domainsQuery.error)}
            </p>
            <button
              type="button"
              onClick={() => void domainsQuery.refetch()}
              className="mt-3 rounded-control bg-subtle px-3 py-1.5 text-body font-medium text-brand hover:bg-[var(--bg-canvas)]"
            >
              重试
            </button>
          </div>
        </div>
      ) : null}

      {noDomains ? (
        <div className="absolute inset-0 z-20 flex items-center justify-center p-6">
          <div className="max-w-md rounded-panel bg-surface p-6 text-center">
            <p className="text-title font-semibold text-primary">
              {pausedOnly ? "所有关注领域均已停用" : "暂无图谱数据"}
            </p>
            <p className="mt-2 text-body leading-relaxed text-secondary">
              {pausedOnly
                ? "重新启用领域后，其图谱内容会重新出现在画布中。"
                : hasAnyDomains
                  ? "已有领域尚未产生实体。后台抽取完成后会自动显示。"
                  : "创建关注领域并订阅数据信源后，抽取完成的知识实体将自动出现在这里。"}
            </p>
            <div className="mt-4 flex items-center justify-center gap-2">
              {onOpenDomains ? (
                <button
                  type="button"
                  onClick={onOpenDomains}
                  className="rounded-control bg-brand px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)]"
                >
                  前往领域演化
                </button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      {graphLoading ? (
        <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center">
          <span className="rounded-control bg-surface px-4 py-2 text-body text-secondary shadow-float">
            正在加载图谱…
          </span>
        </div>
      ) : null}

      {graphError ? (
        <div className="absolute inset-0 z-20 flex items-center justify-center p-6">
          <div className="max-w-md rounded-panel bg-surface p-6 text-center shadow-float">
            <p className="text-body font-semibold text-primary">
              加载图谱失败
            </p>
            <p className="mt-1 text-caption text-danger">
              {errorMessage(graphQuery.error)}
            </p>
            <button
              type="button"
              onClick={() => void graphQuery.refetch()}
              className="mt-3 rounded-control bg-subtle px-3 py-1.5 text-body font-medium text-brand hover:bg-[var(--bg-canvas)]"
            >
              重试
            </button>
          </div>
        </div>
      ) : null}

      {noNodes && !graphError ? (
        <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center p-6">
          <div className="max-w-md rounded-panel bg-surface p-6 text-center shadow-float">
            <p className="text-body font-semibold text-primary">
              该领域暂无实体节点
            </p>
            <p className="mt-1 text-caption text-muted">
              等待后台抽取完成后，图谱会自动刷新。
            </p>
          </div>
        </div>
      ) : null}

      <InspectorDrawer
        selectedNodeId={selectedNodeId}
        selectedEdgeId={selectedEdgeId}
        entityDetail={entityQuery.data}
        relationDetail={relationQuery.data}
        loading={detailLoading}
        error={detailError}
        onClose={closeDrawer}
        onSelectNode={selectNode}
        onSelectRelation={selectRelation}
      />
    </div>
  );
}
