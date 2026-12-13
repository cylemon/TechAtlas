import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";

import type { GraphEdge, GraphNode } from "../../lib/types";
import {
  NODE_HEIGHT,
  NODE_WIDTH,
  fitViewport,
  getGraphMetrics,
  layoutGraph,
  type GraphPosition,
  type GraphViewport,
} from "./graphLayout";
import {
  ENTITY_TYPE_LABELS,
  INFERRED_EDGE_DASH,
  SUPERSEDED_EDGE_DASH,
  relationTypeLabel,
  shouldShowAiInferred,
} from "./graphLabels";

const ENTITY_KEYS: Record<string, string> = {
  CONCEPT: "concept",
  TECHNIQUE: "technique",
  TOOL: "tool",
  APPLICATION: "application",
  BENCHMARK: "benchmark",
  CUSTOM_ENTITY: "custom",
};

function entityKey(type: string): string {
  return ENTITY_KEYS[type] ?? "custom";
}

function badgeLabel(node: GraphNode): string {
  if (node.is_root) return "领域";
  return ENTITY_TYPE_LABELS[node.entity_type] ?? "开放自定义";
}

function textWidth(value: string): number {
  return [...value].reduce(
    (total, character) =>
      total + (character.charCodeAt(0) > 255 ? 12 : 7),
    0,
  );
}

function truncate(value: string, max: number): string {
  return value.length > max ? `${value.slice(0, max - 1)}…` : value;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

interface EdgeGeometry {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

function edgeGeometry(
  source: GraphPosition,
  target: GraphPosition,
  nodeWidth: number,
  nodeHeight: number,
): EdgeGeometry {
  const dx = target.x - source.x;
  const dy = target.y - source.y;
  const distance = Math.max(
    1,
    Math.hypot(dx, dy),
  );
  const scale = Math.min(
    nodeWidth / 2 / Math.max(Math.abs(dx), 0.001),
    nodeHeight / 2 / Math.max(Math.abs(dy), 0.001),
  );
  const x1 = source.x + dx * scale;
  const y1 = source.y + dy * scale;
  const x2 = target.x - dx * scale;
  const y2 = target.y - dy * scale;
  const ux = dx / distance;
  const uy = dy / distance;
  return {
    x1,
    y1,
    x2: x2 - ux * 2,
    y2: y2 - uy * 2,
  };
}

export interface GraphFocusRequest {
  nodeId: string;
  nonce: number;
}

interface GraphCanvasProps {
  nodes: GraphNode[];
  edges: GraphEdge[];
  storageKey: string;
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  focusRequest: GraphFocusRequest | null;
  onSelectNode: (entityId: string) => void;
  onSelectEdge: (relationId: string) => void;
  onClearSelection: () => void;
}

export function GraphCanvas({
  nodes,
  edges,
  storageKey,
  selectedNodeId,
  selectedEdgeId,
  focusRequest,
  onSelectNode,
  onSelectEdge,
  onClearSelection,
}: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [viewport, setViewport] = useState<GraphViewport>({
    zoom: 1,
    pan: { x: 0, y: 0 },
  });
  const [zoomDraft, setZoomDraft] = useState<string | null>(null);
  const cancelZoomEditRef = useRef(false);
  const [dragging, setDragging] = useState(false);
  const [nodeOffsets, setNodeOffsets] = useState<
    Record<string, GraphPosition>
  >({});
  const [offsetsReadyKey, setOffsetsReadyKey] = useState<
    string | null
  >(null);
  const viewportRef = useRef(viewport);
  const fittedKeyRef = useRef<string | null>(null);
  const renderedNodeIdsRef = useRef<Set<string>>(new Set());
  const nodeOffsetsRef = useRef(nodeOffsets);
  const layoutCacheRef = useRef<{
    storageKey: string;
    signature: string;
    positions: Map<string, GraphPosition>;
  } | null>(null);
  const dragRef = useRef<{
    startX: number;
    startY: number;
    panX: number;
    panY: number;
  } | null>(null);
  const nodeDragRef = useRef<{
    nodeId: string;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);
  const suppressClickRef = useRef(false);

  const signature = useMemo(() => {
    const nodePart = nodes
      .map((node) => node.id)
      .sort()
      .join("|");
    const edgePart = edges
      .map(
        (edge) =>
          `${edge.source_entity_id}>${edge.target_entity_id}`,
      )
      .sort()
      .join("|");
    return `${nodePart}::${edgePart}`;
  }, [nodes, edges]);

  const metrics = useMemo(
    () => getGraphMetrics(nodes.length),
    [nodes.length],
  );

  const positions = useMemo(() => {
    const cached = layoutCacheRef.current;
    if (
      cached?.storageKey === storageKey &&
      cached.signature === signature
    ) {
      return cached.positions;
    }
    // An empty cached map means the first payload has not arrived yet; run
    // the full layout for that first batch instead of treating every node
    // as an incremental addition on an expanding spiral.
    if (
      !cached ||
      cached.storageKey !== storageKey ||
      cached.positions.size === 0
    ) {
      const next = layoutGraph(nodes, edges);
      layoutCacheRef.current = {
        storageKey,
        signature,
        positions: next,
      };
      return next;
    }

    // Keep existing nodes stable and place only newly arrived nodes near
    // their neighbours. A full force layout on every incremental update
    // makes large graphs jump and is prohibitively expensive.
    const next = new Map(cached.positions);
    const currentIds = new Set(nodes.map((node) => node.id));
    for (const id of [...next.keys()]) {
      if (!currentIds.has(id)) next.delete(id);
    }
    const neighbours = new Map<string, string[]>();
    for (const edge of edges) {
      if (!next.has(edge.source_entity_id)) {
        neighbours.set(edge.source_entity_id, [
          ...(neighbours.get(edge.source_entity_id) ?? []),
          edge.target_entity_id,
        ]);
      }
      if (!next.has(edge.target_entity_id)) {
        neighbours.set(edge.target_entity_id, [
          ...(neighbours.get(edge.target_entity_id) ?? []),
          edge.source_entity_id,
        ]);
      }
    }
    const newNodes = nodes.filter((node) => !next.has(node.id));
    const existing = [...next.values()];
    const graphCenter =
      existing.length > 0
        ? {
            x:
              existing.reduce((sum, position) => sum + position.x, 0) /
              existing.length,
            y:
              existing.reduce((sum, position) => sum + position.y, 0) /
              existing.length,
          }
        : { x: 0, y: 0 };
    const minDx = metrics.width + 18;
    const minDy = metrics.height + 12;
    newNodes.forEach((node, index) => {
      const anchors = (neighbours.get(node.id) ?? [])
        .map((id) => next.get(id))
        .filter((position): position is GraphPosition =>
          Boolean(position),
        );
      const origin = anchors[0] ?? graphCenter;
      const spreadAngle = index * 2.399963;
      let candidate: GraphPosition = {
        x: origin.x,
        y: origin.y,
      };
      // Prefer a free slot close to the anchor/centroid rather than a fixed
      // 220px jump. This keeps newly admitted nodes inside the existing
      // visual cluster until the viewport refits.
      for (let ring = 0; ring < 12; ring += 1) {
        const radiusX =
          (metrics.width * 1.15 + 24) * (1 + ring * 0.45);
        const radiusY =
          (metrics.height * 1.9 + 18) * (1 + ring * 0.45);
        let found = false;
        for (let step = 0; step < 8; step += 1) {
          const angle =
            spreadAngle + (step / 8) * Math.PI * 2;
          const spot = {
            x: origin.x + Math.cos(angle) * radiusX,
            y: origin.y + Math.sin(angle) * radiusY,
          };
          // Keep the last candidate as a fallback so an extremely crowded
          // graph does not stack a new node directly on its anchor.
          candidate = spot;
          const free = [...next.values()].every(
            (position) =>
              Math.abs(position.x - spot.x) >= minDx ||
              Math.abs(position.y - spot.y) >= minDy,
          );
          if (free) {
            found = true;
            break;
          }
        }
        if (found) break;
      }
      next.set(node.id, candidate);
    });
    layoutCacheRef.current = {
      storageKey,
      signature,
      positions: next,
    };
    return next;
  }, [signature, nodes, edges, storageKey, metrics]);

  const displayPositions = useMemo(() => {
    if (Object.keys(nodeOffsets).length === 0) return positions;
    const next = new Map<string, GraphPosition>();
    for (const [id, position] of positions) {
      const offset = nodeOffsets[id];
      next.set(
        id,
        offset
          ? {
              x: position.x + offset.x,
              y: position.y + offset.y,
            }
          : position,
      );
    }
    return next;
  }, [positions, nodeOffsets]);

  useEffect(() => {
    nodeOffsetsRef.current = nodeOffsets;
  }, [nodeOffsets]);

  useEffect(() => {
    setOffsetsReadyKey(null);
    try {
      const raw = window.localStorage.getItem(
        `${storageKey}.node-positions`,
      );
      if (raw) {
        const parsed = JSON.parse(raw) as Record<
          string,
          GraphPosition
        >;
        setNodeOffsets(parsed ?? {});
      } else {
        setNodeOffsets({});
      }
    } catch {
      setNodeOffsets({});
    }
    setOffsetsReadyKey(storageKey);
  }, [storageKey]);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const update = () => {
      const rect = element.getBoundingClientRect();
      setSize({ width: rect.width, height: rect.height });
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    viewportRef.current = viewport;
  }, [viewport]);

  // Entering the canvas (mount or domain switch) and newly admitted nodes
  // always refit the whole group into view. The group's bounding-box center
  // becomes the canvas center, so an irregular cluster still reads as
  // centered. Ordinary 10s refreshes that only change edge data leave the
  // user's current zoom/pan untouched.
  useEffect(() => {
    if (
      size.width <= 0 ||
      size.height <= 0 ||
      displayPositions.size === 0 ||
      offsetsReadyKey !== storageKey
    ) {
      return;
    }
    const currentIds = new Set(nodes.map((node) => node.id));
    const isNewGraph = fittedKeyRef.current !== storageKey;
    const hasNewNodes = [...currentIds].some(
      (id) => !renderedNodeIdsRef.current.has(id),
    );
    if (!isNewGraph && !hasNewNodes) return;
    if (dragging) return;
    setViewport(
      fitViewport(
        displayPositions,
        size.width,
        size.height,
        metrics.scale,
      ),
    );
    fittedKeyRef.current = storageKey;
    renderedNodeIdsRef.current = currentIds;
  }, [
    displayPositions,
    dragging,
    metrics.scale,
    nodes,
    offsetsReadyKey,
    size.height,
    size.width,
    storageKey,
  ]);

  useEffect(() => {
    if (!focusRequest) return;
    if (size.width <= 0 || size.height <= 0) return;
    const position = displayPositions.get(focusRequest.nodeId);
    if (!position) return;
    const current = viewportRef.current;
    const zoom = clamp(current.zoom < 1 ? 1.2 : current.zoom, 0.3, 3);
    setViewport({
      zoom,
      pan: {
        x: size.width / 2 - position.x * zoom,
        y: size.height / 2 - position.y * zoom,
      },
    });
  }, [focusRequest, displayPositions, size.height, size.width]);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const mouseX = event.clientX - rect.left;
      const mouseY = event.clientY - rect.top;
      const current = viewportRef.current;
      const factor = event.deltaY < 0 ? 1.08 : 0.92;
      const nextZoom = clamp(current.zoom * factor, 0.3, 3);
      const next: GraphViewport = {
        zoom: nextZoom,
        pan: {
          x:
            mouseX -
            ((mouseX - current.pan.x) / current.zoom) * nextZoom,
          y:
            mouseY -
            ((mouseY - current.pan.y) / current.zoom) * nextZoom,
        },
      };
      setViewport(next);
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, []);

  const applyZoomPercent = (percent: number) => {
    const nextZoom = clamp(percent / 100, 0.3, 3);
    const centerX = size.width / 2;
    const centerY = size.height / 2;
    const current = viewportRef.current;
    setViewport({
      zoom: nextZoom,
      pan: {
        x:
          centerX -
          ((centerX - current.pan.x) / current.zoom) * nextZoom,
        y:
          centerY -
          ((centerY - current.pan.y) / current.zoom) * nextZoom,
      },
    });
  };

  const commitZoomDraft = () => {
    if (cancelZoomEditRef.current) {
      cancelZoomEditRef.current = false;
      setZoomDraft(null);
      return;
    }
    if (zoomDraft === null) return;
    const trimmed = zoomDraft.trim();
    const value = Number(trimmed);
    if (trimmed !== "" && Number.isFinite(value)) {
      applyZoomPercent(value);
    }
    setZoomDraft(null);
  };

  const zoomBy = (factor: number) => {
    setZoomDraft(null);
    applyZoomPercent(viewportRef.current.zoom * factor * 100);
  };

  const fitToCanvas = () => {
    setViewport(
      fitViewport(
        displayPositions,
        size.width,
        size.height,
        metrics.scale,
      ),
    );
  };

  const handlePointerDown = (
    event: ReactPointerEvent<SVGSVGElement>,
  ) => {
    const target = event.target as Element;
    if (target.getAttribute("data-pan-surface") !== "true") {
      return;
    }
    const current = viewportRef.current;
    dragRef.current = {
      startX: event.clientX,
      startY: event.clientY,
      panX: current.pan.x,
      panY: current.pan.y,
    };
    setDragging(true);
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handlePointerMove = (
    event: ReactPointerEvent<SVGSVGElement>,
  ) => {
    const drag = dragRef.current;
    if (!drag) return;
    setViewport({
      zoom: viewportRef.current.zoom,
      pan: {
        x: drag.panX + (event.clientX - drag.startX),
        y: drag.panY + (event.clientY - drag.startY),
      },
    });
  };

  const handlePointerUp = () => {
    dragRef.current = null;
    setDragging(false);
  };

  const handleNodePointerDown = (
    event: ReactPointerEvent<SVGGElement>,
    nodeId: string,
  ) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    const offset = nodeOffsetsRef.current[nodeId] ?? {
      x: 0,
      y: 0,
    };
    nodeDragRef.current = {
      nodeId,
      startX: event.clientX,
      startY: event.clientY,
      originX: offset.x,
      originY: offset.y,
      moved: false,
    };
    suppressClickRef.current = false;
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handleNodePointerMove = (
    event: ReactPointerEvent<SVGGElement>,
  ) => {
    const drag = nodeDragRef.current;
    if (!drag) return;
    event.stopPropagation();
    const dx = (event.clientX - drag.startX) / viewportRef.current.zoom;
    const dy = (event.clientY - drag.startY) / viewportRef.current.zoom;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
      drag.moved = true;
      suppressClickRef.current = true;
    }
    setNodeOffsets((current) => ({
      ...current,
      [drag.nodeId]: {
        x: drag.originX + dx,
        y: drag.originY + dy,
      },
    }));
  };

  const handleNodePointerUp = (
    event: ReactPointerEvent<SVGGElement>,
  ) => {
    if (!nodeDragRef.current) return;
    event.stopPropagation();
    nodeDragRef.current = null;
    try {
      window.localStorage.setItem(
        `${storageKey}.node-positions`,
        JSON.stringify(nodeOffsetsRef.current),
      );
    } catch {
      // Local storage is best effort.
    }
  };

  const resetNodePositions = () => {
    setNodeOffsets({});
    try {
      window.localStorage.removeItem(
        `${storageKey}.node-positions`,
      );
    } catch {
      // Local storage is best effort.
    }
    setViewport(
      fitViewport(
        positions,
        size.width,
        size.height,
        metrics.scale,
      ),
    );
  };

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full overflow-hidden"
    >
      <svg
        width="100%"
        height="100%"
        className={dragging ? "cursor-grabbing" : "cursor-grab"}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onClick={(event) => {
          if (
            (event.target as Element).getAttribute(
              "data-pan-surface",
            ) === "true"
          ) {
            onClearSelection();
          }
        }}
      >
        <defs>
          <pattern
            id="graph-grid"
            width="40"
            height="40"
            patternUnits="userSpaceOnUse"
          >
            <path
              d="M 40 0 L 0 0 0 40"
              fill="none"
              style={{ stroke: "var(--border-default)" }}
              strokeWidth="1"
              opacity="0.55"
            />
          </pattern>
          <marker
            id="graph-arrow"
            markerWidth="8"
            markerHeight="8"
            refX="7"
            refY="4"
            orient="auto"
            markerUnits="strokeWidth"
          >
            <path
              d="M0,0 L8,4 L0,8 z"
              style={{ fill: "var(--graph-edge)" }}
            />
          </marker>
          <marker
            id="graph-arrow-selected"
            markerWidth="8"
            markerHeight="8"
            refX="7"
            refY="4"
            orient="auto"
            markerUnits="strokeWidth"
          >
            <path
              d="M0,0 L8,4 L0,8 z"
              style={{ fill: "var(--color-brand)" }}
            />
          </marker>
        </defs>

        <rect
          data-pan-surface="true"
          width="100%"
          height="100%"
          style={{ fill: "var(--bg-canvas)" }}
        />
        <rect
          data-pan-surface="true"
          width="100%"
          height="100%"
          fill="url(#graph-grid)"
        />

        <g
          transform={`translate(${viewport.pan.x}, ${viewport.pan.y}) scale(${viewport.zoom})`}
        >
          {edges.map((edge) => {
            const source = displayPositions.get(
              edge.source_entity_id,
            );
            const target = displayPositions.get(
              edge.target_entity_id,
            );
            if (!source || !target) return null;
            const geometry = edgeGeometry(
              source,
              target,
              metrics.width,
              metrics.height,
            );
            const midX = (geometry.x1 + geometry.x2) / 2;
            let labelY = (geometry.y1 + geometry.y2) / 2 - 10;
            for (let pass = 0; pass < 3; pass += 1) {
              const hit = nodes.find((node) => {
                const position = displayPositions.get(node.id);
                if (!position) return false;
                return (
                  Math.abs(midX - position.x) <
                    metrics.width / 2 + 6 &&
                  Math.abs(labelY - position.y) <
                    metrics.height / 2 + 6
                );
              });
              if (!hit) break;
              const hitPosition = displayPositions.get(hit.id);
              if (!hitPosition) break;
              labelY = hitPosition.y - metrics.height / 2 - 12;
            }
            const selected = edge.id === selectedEdgeId;
            const superseded = edge.superseded_at !== null;
            const stroke = selected
              ? "var(--color-brand)"
              : "var(--graph-edge)";
            const label = truncate(
              `${relationTypeLabel(edge)} ►`,
              12,
            );
            const labelWidth = Math.min(
              230,
              Math.max(54, textWidth(label) + 18),
            );
            return (
              <g
                key={edge.id}
                onClick={(event) => {
                  event.stopPropagation();
                  onSelectEdge(edge.id);
                }}
                onPointerDown={(event) => event.stopPropagation()}
                className="cursor-pointer"
                opacity={superseded ? 0.45 : 1}
              >
                <line
                  x1={geometry.x1}
                  y1={geometry.y1}
                  x2={geometry.x2}
                  y2={geometry.y2}
                  stroke="transparent"
                  strokeWidth={16}
                />
                <line
                  x1={geometry.x1}
                  y1={geometry.y1}
                  x2={geometry.x2}
                  y2={geometry.y2}
                  style={{ stroke }}
                  strokeWidth={selected ? 2.4 : 1.8}
                  strokeDasharray={
                    superseded
                      ? SUPERSEDED_EDGE_DASH
                      : edge.is_inferred
                        ? INFERRED_EDGE_DASH
                        : undefined
                  }
                  markerEnd={
                    selected
                      ? "url(#graph-arrow-selected)"
                      : "url(#graph-arrow)"
                  }
                />
                <rect
                  x={midX - labelWidth / 2}
                  y={labelY - 9}
                  width={labelWidth}
                  height={18}
                  rx={5}
                  style={{ fill: "var(--graph-label-bg)" }}
                />
                <text
                  x={midX}
                  y={labelY + 4}
                  textAnchor="middle"
                  fontSize={12}
                  fontWeight={600}
                  style={{ fill: stroke }}
                >
                  {label}
                </text>
              </g>
            );
          })}

          {nodes.map((node) => {
            const position = displayPositions.get(node.id);
            if (!position) return null;
            const isDomainRoot = node.is_root;
            const key = isDomainRoot
              ? "domain"
              : entityKey(node.entity_type);
            const selected = node.id === selectedNodeId;
            const badge = badgeLabel(node);
            const badgeWidth = Math.max(54, textWidth(badge) + 12);
            return (
              <g
                key={node.id}
                transform={`translate(${position.x}, ${position.y}) scale(${metrics.scale})`}
                className={
                  nodeDragRef.current?.nodeId === node.id
                    ? "cursor-grabbing select-none"
                    : "cursor-grab select-none"
                }
                onClick={(event) => {
                  event.stopPropagation();
                  if (suppressClickRef.current) {
                    suppressClickRef.current = false;
                    return;
                  }
                  onSelectNode(node.id);
                }}
                onPointerDown={(event) =>
                  handleNodePointerDown(event, node.id)
                }
                onPointerMove={handleNodePointerMove}
                onPointerUp={handleNodePointerUp}
                onPointerCancel={handleNodePointerUp}
              >
                {selected ? (
                  <rect
                    x={-NODE_WIDTH / 2 - 3}
                    y={-NODE_HEIGHT / 2 - 3}
                    width={NODE_WIDTH + 6}
                    height={NODE_HEIGHT + 6}
                    rx={14}
                    fill="none"
                    style={{ stroke: "var(--color-brand)" }}
                    strokeWidth={2}
                  />
                ) : null}
                <rect
                  x={-NODE_WIDTH / 2}
                  y={-NODE_HEIGHT / 2}
                  width={NODE_WIDTH}
                  height={NODE_HEIGHT}
                  rx={11}
                  style={{ fill: `var(--entity-${key}-fill)` }}
                  stroke="none"
                />
                <rect
                  x={-NODE_WIDTH / 2 + 8}
                  y={-NODE_HEIGHT / 2 + 5}
                  width={badgeWidth}
                  height={17}
                  rx={4}
                  style={{
                    fill: `var(--entity-${key}-badge)`,
                  }}
                />
                <text
                  x={-NODE_WIDTH / 2 + 8 + badgeWidth / 2}
                  y={-NODE_HEIGHT / 2 + 17}
                  textAnchor="middle"
                  fontSize={12}
                  fontWeight={700}
                  style={{
                    fill: `var(--entity-${key}-badge-text)`,
                  }}
                >
                  {badge}
                </text>
                {shouldShowAiInferred(
                  node.is_inferred,
                  node.proposed_by,
                ) ? (
                  <text
                    x={NODE_WIDTH / 2 - 10}
                    y={-NODE_HEIGHT / 2 + 17}
                    textAnchor="end"
                    fontSize={12}
                    fontWeight={700}
                    style={{ fill: "var(--status-inferred)" }}
                  >
                    AI 推断
                  </text>
                ) : null}
                <text
                  x={0}
                  y={14}
                  textAnchor="middle"
                  fontSize={12}
                  fontWeight={700}
                  style={{ fill: `var(--entity-${key}-text)` }}
                >
                  {truncate(node.name, 15)}
                </text>
              </g>
            );
          })}
        </g>
      </svg>

      <div
        className="absolute bottom-4 right-4 z-10 flex items-center gap-1 rounded-control bg-surface p-1"
        onWheel={(event) => event.stopPropagation()}
      >
        <button
          type="button"
          onClick={() => zoomBy(1.15)}
          className="rounded-chip px-2 py-1 text-body font-semibold text-secondary transition-colors hover:bg-subtle hover:text-primary"
          aria-label="放大"
        >
          +
        </button>
        <span className="flex items-center gap-0.5">
          <input
            value={zoomDraft ?? String(Math.round(viewport.zoom * 100))}
            onFocus={(event) => {
              setZoomDraft(String(Math.round(viewport.zoom * 100)));
              event.currentTarget.select();
            }}
            onChange={(event) => {
              setZoomDraft(
                event.target.value.replace(/\D/g, "").slice(0, 3),
              );
            }}
            onBlur={commitZoomDraft}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                commitZoomDraft();
                event.currentTarget.blur();
              } else if (event.key === "Escape") {
                cancelZoomEditRef.current = true;
                setZoomDraft(null);
                event.currentTarget.blur();
              }
            }}
            inputMode="numeric"
            aria-label="缩放比例（百分比）"
            className="w-8 rounded-chip bg-transparent text-center font-mono text-caption text-muted focus:bg-subtle"
          />
          <span className="text-caption text-muted">%</span>
        </span>
        <button
          type="button"
          onClick={() => zoomBy(0.87)}
          className="rounded-chip px-2 py-1 text-body font-semibold text-secondary transition-colors hover:bg-subtle hover:text-primary"
          aria-label="缩小"
        >
          −
        </button>
        <button
          type="button"
          onClick={fitToCanvas}
          className="rounded-chip px-2 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
        >
          适应
        </button>
        <button
          type="button"
          onClick={resetNodePositions}
          className="rounded-chip px-2 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
        >
          重置节点
        </button>
      </div>
    </div>
  );
}
