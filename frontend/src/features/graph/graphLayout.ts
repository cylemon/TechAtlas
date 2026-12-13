import type { GraphEdge, GraphNode } from "../../lib/types";

export const NODE_WIDTH = 168;
export const NODE_HEIGHT = 48;

/** Smallest on-canvas node scale. Nodes shrink with graph size but never
 * below this so the 12px labels stay as legible as the canvas allows. */
const MIN_NODE_SCALE = 0.72;

export interface GraphPosition {
  x: number;
  y: number;
}

export interface GraphViewport {
  zoom: number;
  pan: GraphPosition;
}

export interface GraphMetrics {
  scale: number;
  width: number;
  height: number;
}

function hashString(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

function createRandom(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state += 0x6d2b79f5;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/**
 * Node size adapts to graph size: small graphs keep full-size cards so their
 * names stay readable, dense graphs progressively shrink the cards. Because
 * the layout below also shrinks the per-node footprint, dense graphs pack into
 * a much smaller world instead of stretching far beyond the viewport.
 */
export function getGraphMetrics(count: number): GraphMetrics {
  const scale =
    count <= 20
      ? 1
      : clamp(1 - (count - 20) / 420, MIN_NODE_SCALE, 1);
  return {
    scale,
    width: NODE_WIDTH * scale,
    height: NODE_HEIGHT * scale,
  };
}

/**
 * Dense graphs use a compact, centered spiral grid instead of a force layout.
 * A force layout at 50+ wide cards cannot guarantee non-overlap, and pushing
 * overlaps apart makes the cluster tall and forces the viewport to zoom out.
 * The grid keeps a viewport-like aspect, orders the most connected nodes near
 * the center, and keeps every card visible when fitted.
 */
const GRID_LAYOUT_THRESHOLD = 48;
const GRID_TARGET_ASPECT = 1.6;
const GRID_GAP_X = 20;
const GRID_GAP_Y = 10;

function packGrid(
  nodes: GraphNode[],
  nodeWidth: number,
  nodeHeight: number,
  centerX: number,
  centerY: number,
): Map<string, GraphPosition> {
  const count = nodes.length;
  const stepX = nodeWidth + GRID_GAP_X;
  const stepY = nodeHeight + GRID_GAP_Y;

  let bestCols = 1;
  let bestRows = count;
  let bestScore = Infinity;
  for (let cols = 1; cols <= count; cols += 1) {
    const rows = Math.ceil(count / cols);
    const width = (cols - 1) * stepX + nodeWidth;
    const height = (rows - 1) * stepY + nodeHeight;
    const aspect = width / Math.max(1, height);
    const emptyRatio = (cols * rows - count) / count;
    const score =
      Math.abs(Math.log(aspect / GRID_TARGET_ASPECT)) +
      emptyRatio * 0.02;
    if (score < bestScore) {
      bestScore = score;
      bestCols = cols;
      bestRows = rows;
    }
  }

  const colCenter = (bestCols - 1) / 2;
  const rowCenter = (bestRows - 1) / 2;
  const cells: Array<{
    x: number;
    y: number;
    ring: number;
    angle: number;
  }> = [];
  for (let row = 0; row < bestRows; row += 1) {
    for (let col = 0; col < bestCols; col += 1) {
      const dx = col - colCenter;
      const dy = row - rowCenter;
      cells.push({
        x: dx * stepX,
        y: dy * stepY,
        ring: dx * dx + dy * dy,
        angle: Math.atan2(dy, dx),
      });
    }
  }
  cells.sort(
    (first, second) =>
      first.ring - second.ring || first.angle - second.angle,
  );

  const ordered = [...nodes].sort((first, second) => {
    if (first.is_root !== second.is_root) {
      return first.is_root ? -1 : 1;
    }
    const degreeDiff =
      (second.degree ?? 0) - (first.degree ?? 0);
    if (degreeDiff !== 0) return degreeDiff;
    return first.id.localeCompare(second.id);
  });

  const positions = new Map<string, GraphPosition>();
  const jitterX = GRID_GAP_X * 0.4;
  const jitterY = GRID_GAP_Y * 0.4;
  ordered.forEach((node, index) => {
    const cell = cells[index];
    const random = createRandom(hashString(node.id));
    positions.set(node.id, {
      x:
        cell.x +
        (node.is_root ? 0 : (random() - 0.5) * 2 * jitterX),
      y:
        cell.y +
        (node.is_root ? 0 : (random() - 0.5) * 2 * jitterY),
    });
  });

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const position of positions.values()) {
    minX = Math.min(minX, position.x);
    maxX = Math.max(maxX, position.x);
    minY = Math.min(minY, position.y);
    maxY = Math.max(maxY, position.y);
  }
  const offsetX = centerX - (minX + maxX) / 2;
  const offsetY = centerY - (minY + maxY) / 2;
  for (const [id, position] of positions) {
    positions.set(id, {
      x: position.x + offsetX,
      y: position.y + offsetY,
    });
  }
  return positions;
}

export function layoutGraph(
  nodes: GraphNode[],
  edges: GraphEdge[],
): Map<string, GraphPosition> {
  const positions = new Map<string, GraphPosition>();
  if (nodes.length === 0) return positions;

  const count = nodes.length;
  const { width: nodeWidth, height: nodeHeight } =
    getGraphMetrics(count);

  // Per-node footprint grows only slightly beyond the card itself; the
  // force layout compacts around it. This is the key difference from the
  // old fixed 220px spacing, which made the world grow ~sqrt(n) faster.
  const perNodeArea = nodeWidth * nodeHeight * 2.1;
  const worldArea = perNodeArea * Math.max(count, 3.2);
  const aspect = 1.6;
  const worldWidth = Math.max(
    nodeWidth * 2.8,
    Math.sqrt(worldArea * aspect),
  );
  const worldHeight = Math.max(
    nodeHeight * 4.5,
    Math.sqrt(worldArea / aspect),
  );
  const centerX = worldWidth / 2;
  const centerY = worldHeight / 2;

  if (count > GRID_LAYOUT_THRESHOLD) {
    return packGrid(
      nodes,
      nodeWidth,
      nodeHeight,
      centerX,
      centerY,
    );
  }

  const spread = Math.min(worldWidth, worldHeight) * 0.3;
  const points = nodes.map((node, index) => {
    const random = createRandom(hashString(node.id));
    const angle =
      (index / count) * Math.PI * 2 + (random() - 0.5) * 0.6;
    const radius = count === 1 ? 0 : spread * (0.35 + random() * 0.65);
    return {
      id: node.id,
      isRoot: Boolean(node.is_root),
      x: centerX + Math.cos(angle) * radius * 1.35,
      y: centerY + Math.sin(angle) * radius,
      vx: 0,
      vy: 0,
    };
  });
  const byId = new Map(points.map((point) => [point.id, point]));

  const k = Math.sqrt(worldArea / Math.max(count, 1)) * 0.9;
  const iterations = count > 140 ? 120 : 220;
  let temperature = Math.min(worldWidth, worldHeight) / 8;

  for (let iteration = 0; iteration < iterations; iteration += 1) {
    for (const point of points) {
      point.vx = 0;
      point.vy = 0;
    }

    for (let i = 0; i < points.length; i += 1) {
      for (let j = i + 1; j < points.length; j += 1) {
        const first = points[i];
        const second = points[j];
        // Nodes are wide rectangles; compress the x delta so repulsion
        // spreads them horizontally more than vertically.
        const dx = (first.x - second.x) / 1.6;
        const dy = first.y - second.y;
        const distance = Math.max(1, Math.hypot(dx, dy));
        const force = (k * k) / distance;
        const fx = (dx / distance) * force;
        const fy = (dy / distance) * force;
        first.vx += fx;
        first.vy += fy;
        second.vx -= fx;
        second.vy -= fy;
      }
    }

    for (const edge of edges) {
      const source = byId.get(edge.source_entity_id);
      const target = byId.get(edge.target_entity_id);
      if (!source || !target) continue;
      const dx = source.x - target.x;
      const dy = source.y - target.y;
      const distance = Math.max(1, Math.hypot(dx, dy));
      const force = (distance * distance) / k;
      const fx = (dx / distance) * force * 0.45;
      const fy = (dy / distance) * force * 0.45;
      source.vx -= fx;
      source.vy -= fy;
      target.vx += fx;
      target.vy += fy;
    }

    for (const point of points) {
      // Keep the domain anchor near the center of its graph; other nodes
      // orbit around it.
      const gravity = point.isRoot ? 0.09 : 0.018;
      point.vx += (centerX - point.x) * gravity;
      point.vy += (centerY - point.y) * gravity;
      const length = Math.max(1, Math.hypot(point.vx, point.vy));
      const step = Math.min(length, temperature);
      point.x = clamp(
        point.x + (point.vx / length) * step,
        nodeWidth / 2 + 16,
        worldWidth - nodeWidth / 2 - 16,
      );
      point.y = clamp(
        point.y + (point.vy / length) * step,
        nodeHeight / 2 + 12,
        worldHeight - nodeHeight / 2 - 12,
      );
    }
    temperature *= 0.96;
  }

  const minDx = nodeWidth + 20;
  const minDy = nodeHeight + 10;
  // Separate overlapping cards along the axis of least penetration. Do not
  // clamp to the original world here: when the force layout is compact, the
  // cluster is allowed to expand as much as the non-overlap constraint
  // requires, and the viewport fit will size it afterwards.
  for (let pass = 0; pass < 160; pass += 1) {
    let moved = false;
    for (let i = 0; i < points.length; i += 1) {
      for (let j = i + 1; j < points.length; j += 1) {
        const first = points[i];
        const second = points[j];
        const dx = first.x - second.x;
        const dy = first.y - second.y;
        const overlapX = minDx - Math.abs(dx);
        const overlapY = minDy - Math.abs(dy);
        if (overlapX <= 0 || overlapY <= 0) continue;
        moved = true;
        if (overlapX < overlapY) {
          const push = (overlapX / 2 + 0.5) * (dx >= 0 ? 1 : -1);
          first.x += push;
          second.x -= push;
        } else {
          const push = (overlapY / 2 + 0.5) * (dy >= 0 ? 1 : -1);
          first.y += push;
          second.y -= push;
        }
      }
    }
    if (!moved) break;
  }

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const point of points) {
    minX = Math.min(minX, point.x);
    maxX = Math.max(maxX, point.x);
    minY = Math.min(minY, point.y);
    maxY = Math.max(maxY, point.y);
  }
  const offsetX = centerX - (minX + maxX) / 2;
  const offsetY = centerY - (minY + maxY) / 2;
  for (const point of points) {
    positions.set(point.id, {
      x: point.x + offsetX,
      y: point.y + offsetY,
    });
  }
  return positions;
}

/**
 * Fits every node into the viewport and centers the node group. The zoom is
 * capped so a small graph does not blow up into oversized cards, but the
 * compact layout above keeps denser graphs from needing an unreadably small
 * zoom.
 */
export function fitViewport(
  positions: Map<string, GraphPosition>,
  width: number,
  height: number,
  nodeScale = 1,
): GraphViewport {
  if (positions.size === 0 || width <= 0 || height <= 0) {
    return { zoom: 1, pan: { x: 0, y: 0 } };
  }
  const halfWidth = (NODE_WIDTH * nodeScale) / 2;
  const halfHeight = (NODE_HEIGHT * nodeScale) / 2;
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const position of positions.values()) {
    minX = Math.min(minX, position.x - halfWidth);
    maxX = Math.max(maxX, position.x + halfWidth);
    minY = Math.min(minY, position.y - halfHeight);
    maxY = Math.max(maxY, position.y + halfHeight);
  }
  const boundsWidth = Math.max(1, maxX - minX);
  const boundsHeight = Math.max(1, maxY - minY);
  const padding = 72;
  const availableWidth = Math.max(120, width - padding * 2);
  const availableHeight = Math.max(120, height - padding * 2);
  const zoom = clamp(
    Math.min(availableWidth / boundsWidth, availableHeight / boundsHeight),
    0.3,
    1.2,
  );
  return {
    zoom,
    pan: {
      x: width / 2 - ((minX + maxX) / 2) * zoom,
      y: height / 2 - ((minY + maxY) / 2) * zoom,
    },
  };
}
