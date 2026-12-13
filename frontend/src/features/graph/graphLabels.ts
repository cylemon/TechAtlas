import type { GraphEdge, GraphNode } from "../../lib/types";

export const INFERRED_EDGE_DASH = "6 4";
export const SUPERSEDED_EDGE_DASH = "2 4";

export const ENTITY_TYPE_LABELS: Record<string, string> = {
  CONCEPT: "核心概念",
  TECHNIQUE: "技术算法",
  TOOL: "工具框架",
  APPLICATION: "前沿应用",
  BENCHMARK: "评测基准",
  CUSTOM_ENTITY: "开放自定义",
};

export const ENTITY_TYPE_DESCRIPTIONS: Record<string, string> = {
  CONCEPT:
    "领域中的基础理论、范式或抽象概念，用来说明技术路线的底层思想。",
  TECHNIQUE:
    "可复用的具体算法、架构或方法，通常回答「怎么做」。",
  TOOL:
    "可直接使用的软件框架、平台、库或具体模型产品。",
  APPLICATION:
    "技术落地的产业场景或任务领域。",
  BENCHMARK:
    "用于比较技术能力的评测集、榜单或标准测试。",
  CUSTOM_ENTITY:
    "领域特有、无法归入标准类型的节点。",
};

export const RELATION_TYPE_LABELS: Record<string, string> = {
  DEPENDS_ON: "依赖",
  OPTIMIZES: "优化",
  COMBINES_WITH: "融合",
  EVOLVES_FROM: "演进自",
  APPLIES_TO: "应用于",
  EVALUATED_ON: "评测于",
  IS_A: "是一种",
  PART_OF: "包含于",
  USES: "采用",
  IN_DOMAIN: "所属领域",
};

export function entityTypeLabel(
  entityType: string,
  customLabel?: string | null,
): string {
  if (entityType === "CUSTOM_ENTITY" && customLabel) {
    return customLabel;
  }
  return ENTITY_TYPE_LABELS[entityType] ?? "开放自定义";
}

export function entityTypeDisplay(
  entity: Pick<
    GraphNode,
    "entity_type" | "custom_label" | "is_custom" | "is_root"
  >,
): string {
  if (entity.is_root) return "领域根节点";
  const label =
    entity.is_custom && entity.custom_label
      ? entity.custom_label
      : entityTypeLabel(entity.entity_type);
  return label.endsWith("节点") ? label : `${label}节点`;
}

export function entityTypeDescription(
  entity: Pick<
    GraphNode,
    "entity_type" | "is_custom" | "is_root"
  >,
): string {
  if (entity.is_root) {
    return "领域创建时自动生成的图谱锚点，不是抽取出的普通事实节点。";
  }
  if (entity.is_custom) {
    return ENTITY_TYPE_DESCRIPTIONS.CUSTOM_ENTITY;
  }
  return (
    ENTITY_TYPE_DESCRIPTIONS[entity.entity_type] ??
    ENTITY_TYPE_DESCRIPTIONS.CUSTOM_ENTITY
  );
}

export function relationTypeLabel(
  relation: Pick<GraphEdge, "relation_type" | "custom_label"> | {
    relation_type: string | null;
    custom_label: string | null;
  },
): string {
  return (
    relation.custom_label ||
    RELATION_TYPE_LABELS[relation.relation_type ?? ""] ||
    relation.relation_type ||
    "未知关系"
  );
}

export const PROPOSED_BY_LABELS: Record<string, string> = {
  USER_DIALOGUE: "用户提议添加",
  USER_DIRECT: "用户直接编辑",
  ATLAS_ENRICHMENT: "AI 推断补全",
  ATLAS_BRIDGE: "AI 推断补全（图谱桥接）",
  ATLAS_AI: "AI 推断",
  EXTRACTION: "信源抽取",
  SEED_ROOT: "领域根节点",
  MIGRATION: "来源未记录",
};

export function shouldShowAiInferred(
  isInferred: boolean,
  proposedBy: string | null | undefined,
): boolean {
  if (!isInferred) return false;
  return proposedBy !== "USER_DIALOGUE" && proposedBy !== "USER_DIRECT";
}

export function proposedByDescription(
  proposedBy: string | null | undefined,
  isInferred: boolean,
): string {
  const label = PROPOSED_BY_LABELS[proposedBy ?? ""] ?? "来源未记录";
  if (!isInferred) return label;
  if (proposedBy === "USER_DIALOGUE") {
    return `${label}（经 Atlas 对话确认，无原文证据）`;
  }
  if (proposedBy === "USER_DIRECT") {
    return `${label}（无原文证据）`;
  }
  return `${label}（用户确认）`;
}
