import {
  useEffect,
  useId,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { useToast } from "../../components/Toast";
import type {
  KnowledgeCandidate,
  KnowledgeCandidatePatchInput,
  KnowledgeIntegrationPreview,
  KnowledgeItemDecision,
  SeedDomain,
} from "../../lib/types";
import {
  INFERRED_EDGE_DASH,
  entityTypeLabel,
  relationTypeLabel,
} from "../graph/graphLabels";
import {
  useAcceptKnowledgeCandidates,
  useKnowledgeCandidates,
  usePatchKnowledgeCandidate,
  useRejectKnowledgeCandidates,
  useRetryKnowledgeIntegration,
} from "./queries";

const ENTITY_TYPES = [
  "CONCEPT",
  "TECHNIQUE",
  "TOOL",
  "APPLICATION",
  "BENCHMARK",
  "CUSTOM_ENTITY",
] as const;

const RELATION_TYPES = [
  "DEPENDS_ON",
  "OPTIMIZES",
  "COMBINES_WITH",
  "EVOLVES_FROM",
  "APPLIES_TO",
  "EVALUATED_ON",
  "IS_A",
  "PART_OF",
  "USES",
  "CUSTOM_RELATION",
] as const;

const INTEGRATION_META: Record<
  string,
  { label: string; className: string }
> = {
  NOT_STARTED: { label: "等待整合", className: "text-muted" },
  RUNNING: { label: "整合中", className: "text-brand" },
  READY: { label: "待确认", className: "text-verified" },
  FAILED: { label: "整合失败", className: "text-danger" },
  REINTEGRATING: { label: "重新整合中", className: "text-brand" },
  ACCEPTED: { label: "已确认", className: "text-muted" },
  DELETED: { label: "已删除", className: "text-muted" },
};

const ENTITY_BADGE_KEYS: Record<string, string> = {
  CONCEPT: "concept",
  TECHNIQUE: "technique",
  TOOL: "tool",
  APPLICATION: "application",
  BENCHMARK: "benchmark",
};

interface RelationAdmission {
  selectable: boolean;
  defaultSelected: boolean;
  note: string;
}

interface ProposalSelectionState {
  signature: string;
  selected: string[];
}

interface RelationStateApi {
  isSelected: (
    relation: KnowledgeCandidate,
    entity: KnowledgeCandidate,
  ) => boolean;
  admission: (
    relation: KnowledgeCandidate,
    entity: KnowledgeCandidate,
  ) => RelationAdmission;
  onToggle: (relation: KnowledgeCandidate, checked: boolean) => void;
  isExpanded: (relation: KnowledgeCandidate) => boolean;
  onToggleExpand: (relation: KnowledgeCandidate) => void;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" || parsed.protocol === "https:"
      ? value
      : null;
  } catch {
    return null;
  }
}

function integrationStatus(candidate: KnowledgeCandidate): string {
  return candidate.integration?.status ?? "NOT_STARTED";
}

function integrationMeta(candidate: KnowledgeCandidate) {
  return (
    INTEGRATION_META[integrationStatus(candidate)] ??
    INTEGRATION_META.NOT_STARTED
  );
}

function canConfirm(candidate: KnowledgeCandidate): boolean {
  return integrationStatus(candidate) === "READY";
}

function canRetry(candidate: KnowledgeCandidate): boolean {
  return integrationStatus(candidate) === "FAILED";
}

function canOrphan(candidate: KnowledgeCandidate): boolean {
  return ["READY", "FAILED"].includes(integrationStatus(candidate));
}

function canEdit(candidate: KnowledgeCandidate): boolean {
  return !["RUNNING", "REINTEGRATING"].includes(
    integrationStatus(candidate),
  );
}

function itemKey(candidate: KnowledgeCandidate): string {
  return `${candidate.kind}:${candidate.id}`;
}

function itemTitle(candidate: KnowledgeCandidate): string {
  if (candidate.kind === "ENTITY") {
    return candidate.name || "未命名实体";
  }
  return `${candidate.source_name || "?"} → ${
    candidate.target_name || "?"
  }`;
}

function typeLabel(candidate: KnowledgeCandidate): string {
  if (candidate.kind === "ENTITY") {
    return entityTypeLabel(
      candidate.entity_type ?? "",
      candidate.custom_label,
    );
  }
  return relationTypeLabel({
    relation_type: candidate.relation_type,
    custom_label: candidate.custom_label,
  });
}

function entityBadgeStyle(
  entityType: string | null,
): CSSProperties {
  const key = ENTITY_BADGE_KEYS[entityType ?? ""] ?? "custom";
  return {
    backgroundColor: `var(--entity-${key}-badge)`,
    color: `var(--entity-${key}-badge-text)`,
  };
}

function defaultSelection(
  preview: KnowledgeIntegrationPreview | null,
): Set<string> {
  if (!preview || preview.mode === "ORPHAN_ONLY") {
    return new Set<string>();
  }
  return new Set<string>([
    ...preview.proposed_nodes.map((item) => item.temp_id),
    ...preview.proposed_relations.map((item) => item.temp_id),
    ...preview.proposed_paths.map((item) => item.temp_id),
  ]);
}

function allProposalIds(
  preview: KnowledgeIntegrationPreview | null,
): string[] {
  if (!preview) return [];
  return [
    ...preview.proposed_nodes.map((item) => item.temp_id),
    ...preview.proposed_relations.map((item) => item.temp_id),
    ...preview.proposed_paths.map((item) => item.temp_id),
    ...preview.proposed_replacements.map((item) => item.temp_id),
  ];
}

function previewSignature(candidate: KnowledgeCandidate): string {
  const preview = candidate.integration?.preview ?? null;
  if (!preview) return `${candidate.id}:none`;
  return `${candidate.id}:${preview.generated_at ?? ""}:${
    preview.mode ?? ""
  }:${allProposalIds(preview).join("|")}`;
}

function endpointName(
  ref: string,
  preview: KnowledgeIntegrationPreview,
  item: KnowledgeCandidate,
): string {
  if (ref === "ITEM") return itemTitle(item);
  const node = preview.proposed_nodes.find(
    (option) => option.temp_id === ref,
  );
  if (node) return node.name;
  const anchor = preview.anchors.find(
    (option) => option.id === ref,
  );
  return anchor?.name ?? ref;
}

function relationsForEntity(
  entity: KnowledgeCandidate,
  items: KnowledgeCandidate[],
): KnowledgeCandidate[] {
  return items.filter(
    (row) =>
      row.kind === "RELATION" &&
      (row.source_entity_id === entity.id ||
        row.target_entity_id === entity.id),
  );
}

function standaloneRelations(
  items: KnowledgeCandidate[],
): KnowledgeCandidate[] {
  const pendingEntityIds = new Set(
    items
      .filter((row) => row.kind === "ENTITY")
      .map((row) => row.id),
  );
  return items.filter(
    (row) =>
      row.kind === "RELATION" &&
      !(
        row.source_entity_id &&
        pendingEntityIds.has(row.source_entity_id)
      ) &&
      !(
        row.target_entity_id &&
        pendingEntityIds.has(row.target_entity_id)
      ),
  );
}

function relationAdmission(
  relation: KnowledgeCandidate,
  entityId: string,
  items: KnowledgeCandidate[],
): RelationAdmission {
  const otherId =
    relation.source_entity_id === entityId
      ? relation.target_entity_id
      : relation.source_entity_id;
  if (
    !otherId ||
    relation.source_entity_id === relation.target_entity_id
  ) {
    return {
      selectable: false,
      defaultSelected: false,
      note: "关系端点不完整，暂不能随实体入图。",
    };
  }
  const pending = items.find(
    (row) => row.kind === "ENTITY" && row.id === otherId,
  );
  if (pending) {
    if (
      relation.judgment_id &&
      pending.judgment_id === relation.judgment_id
    ) {
      return {
        selectable: true,
        defaultSelected: true,
        note: `将同组确认端点「${pending.name || otherId}」`,
      };
    }
    return {
      selectable: true,
      defaultSelected: true,
      note: `将同时新增端点「${pending.name || otherId}」`,
    };
  }
  const otherExisting =
    relation.source_entity_id === entityId
      ? relation.target_is_existing
      : relation.source_is_existing;
  const otherName =
    relation.source_entity_id === entityId
      ? relation.target_name
      : relation.source_name;
  if (otherExisting) {
    return {
      selectable: true,
      defaultSelected: true,
      note: `另一端点「${otherName || otherId}」已在图谱中`,
    };
  }
  return {
    selectable: false,
    defaultSelected: false,
    note: "另一端点尚不可解析，暂不能随实体入图。",
  };
}

function Badge({
  children,
  className = "text-muted",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold ${className}`}
    >
      {children}
    </span>
  );
}

function ShellModal({
  title,
  description,
  busy,
  onClose,
  children,
  footer,
}: {
  title: string;
  description?: string;
  busy: boolean;
  onClose: () => void;
  children: ReactNode;
  footer: ReactNode;
}) {
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [busy, onClose]);
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--overlay-scrim)] p-4 backdrop-blur-sm"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        className="max-h-[calc(100vh-32px)] w-full max-w-xl overflow-y-auto rounded-panel bg-surface p-5 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--bg-subtle)] pb-3">
          <div>
            <h2 className="text-title font-bold text-primary">
              {title}
            </h2>
            {description ? (
              <p className="mt-0.5 text-caption text-muted">
                {description}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label="关闭"
            className="text-muted transition-colors hover:text-primary disabled:cursor-not-allowed"
          >
            ✕
          </button>
        </div>
        <div className="mt-4 space-y-3">{children}</div>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          {footer}
        </div>
      </div>
    </div>
  );
}

function EditKnowledgeModal({
  candidate,
  busy,
  onClose,
  onSave,
}: {
  candidate: KnowledgeCandidate;
  busy: boolean;
  onClose: () => void;
  onSave: (payload: KnowledgeCandidatePatchInput) => Promise<void>;
}) {
  const isEntity = candidate.kind === "ENTITY";
  const [name, setName] = useState(candidate.name ?? "");
  const [entityType, setEntityType] = useState(
    candidate.entity_type ?? "CONCEPT",
  );
  const [relationType, setRelationType] = useState(
    candidate.relation_type ?? "DEPENDS_ON",
  );
  const [aliases, setAliases] = useState(
    candidate.aliases.join("\n"),
  );
  const [customLabel, setCustomLabel] = useState(
    candidate.custom_label ?? "",
  );
  const [customDefinition, setCustomDefinition] = useState(
    candidate.custom_definition ?? "",
  );
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const effectiveBusy = busy || submitting;
  const inputClass =
    "w-full rounded-control bg-subtle px-3 py-2 text-body text-primary placeholder:text-muted";

  const save = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const payload: KnowledgeCandidatePatchInput = isEntity
        ? {
            name: name.trim(),
            entity_type: entityType,
            aliases: aliases
              .split(/[\n,，]/)
              .map((item) => item.trim())
              .filter(Boolean),
            custom_label: customLabel.trim() || null,
            custom_definition:
              customDefinition.trim() || null,
          }
        : {
            relation_type: relationType,
            custom_label: customLabel.trim() || null,
            custom_definition:
              customDefinition.trim() || null,
          };
      await onSave(payload);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ShellModal
      title={`编辑候选${isEntity ? "实体" : "关系"}`}
      description="修改名称、类型或自定义定义会重新生成整合方案；别名与自定义标签只做展示性保存。"
      busy={effectiveBusy}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={effectiveBusy}
            className="rounded-control bg-subtle px-3 py-1.5 text-body text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => void save()}
            disabled={effectiveBusy}
            className="rounded-control bg-brand px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)] transition-opacity disabled:cursor-not-allowed disabled:opacity-50"
          >
            {effectiveBusy ? "保存中…" : "保存并重新整合"}
          </button>
        </>
      }
    >
      <p className="rounded-control bg-subtle px-3 py-2 text-caption leading-relaxed text-muted">
        保存实质字段后，候选会进入“重新整合中”，完成后可再次查看连接建议。
      </p>
      {isEntity ? (
        <label className="block space-y-1">
          <span className="text-caption font-semibold text-secondary">
            名称
          </span>
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            className={inputClass}
          />
        </label>
      ) : (
        <p className="text-caption text-secondary">
          关系端点：{candidate.source_name || "?"} →{" "}
          {candidate.target_name || "?"}
        </p>
      )}
      <label className="block space-y-1">
        <span className="text-caption font-semibold text-secondary">
          {isEntity ? "实体类型" : "关系类型"}
        </span>
        <select
          value={isEntity ? entityType : relationType}
          onChange={(event) =>
            isEntity
              ? setEntityType(event.target.value)
              : setRelationType(event.target.value)
          }
          className={inputClass}
        >
          {(isEntity ? ENTITY_TYPES : RELATION_TYPES).map(
            (item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ),
          )}
        </select>
      </label>
      {isEntity ? (
        <label className="block space-y-1">
          <span className="text-caption font-semibold text-secondary">
            别名（每行或逗号分隔）
          </span>
          <textarea
            value={aliases}
            onChange={(event) => setAliases(event.target.value)}
            rows={3}
            className={`${inputClass} resize-none`}
          />
        </label>
      ) : null}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="block space-y-1">
          <span className="text-caption font-semibold text-secondary">
            自定义标签
          </span>
          <input
            value={customLabel}
            onChange={(event) =>
              setCustomLabel(event.target.value)
            }
            maxLength={12}
            className={inputClass}
          />
        </label>
        <label className="block space-y-1">
          <span className="text-caption font-semibold text-secondary">
            自定义定义
          </span>
          <input
            value={customDefinition}
            onChange={(event) =>
              setCustomDefinition(event.target.value)
            }
            className={inputClass}
          />
        </label>
      </div>
      {error ? (
        <p className="text-caption text-danger">{error}</p>
      ) : null}
    </ShellModal>
  );
}

function IgnoreKnowledgeModal({
  candidate,
  busy,
  onClose,
  onConfirm,
}: {
  candidate: KnowledgeCandidate;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => Promise<void>;
}) {
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const effectiveBusy = busy || submitting;
  const confirm = async () => {
    setSubmitting(true);
    setError(null);
    try {
      await onConfirm();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };
  return (
    <ShellModal
      title={`忽略候选：${itemTitle(candidate)}`}
      busy={effectiveBusy}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={effectiveBusy}
            className="rounded-control bg-subtle px-3 py-1.5 text-body text-secondary transition-colors hover:bg-[var(--bg-canvas)] hover:text-primary disabled:cursor-not-allowed"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => void confirm()}
            disabled={effectiveBusy}
            className="rounded-control bg-[var(--status-danger)] px-4 py-1.5 text-body font-semibold text-[var(--text-on-solid)] transition-opacity disabled:cursor-not-allowed disabled:opacity-50"
          >
            {effectiveBusy ? "删除中…" : "永久删除"}
          </button>
        </>
      }
    >
      <p className="text-body leading-relaxed text-secondary">
        此操作不可撤销。
      </p>
      <p className="text-caption leading-relaxed text-muted">
        {candidate.kind === "RELATION"
          ? "若其端点也是同一判断产生的待确认实体，会同步删除。"
          : "若存在依附于该实体的待确认关系，会同步删除。"}
      </p>
      {error ? (
        <p className="text-caption text-danger">{error}</p>
      ) : null}
    </ShellModal>
  );
}

function IntegrationPreviewGraph({
  candidate,
  preview,
}: {
  candidate: KnowledgeCandidate;
  preview: KnowledgeIntegrationPreview;
}) {
  const markerId = useId().replace(/:/g, "");
  const itemId = "ITEM";
  const nodeMap = new Map<
    string,
    { id: string; label: string; inferred: boolean }
  >();
  nodeMap.set(itemId, {
    id: itemId,
    label: itemTitle(candidate),
    inferred: candidate.trust === "INFERRED",
  });
  for (const anchor of preview.anchors) {
    nodeMap.set(anchor.id, {
      id: anchor.id,
      label: anchor.name,
      inferred: false,
    });
  }
  for (const node of preview.proposed_nodes) {
    nodeMap.set(node.temp_id, {
      id: node.temp_id,
      label: node.name,
      inferred: node.is_inferred !== false,
    });
  }
  const edges: Array<{
    key: string;
    from: string;
    to: string;
    inferred: boolean;
  }> = [];
  const addEdge = (
    key: string,
    from: string,
    to: string,
    inferred = true,
  ) => {
    if (!nodeMap.has(from) || !nodeMap.has(to)) return;
    edges.push({ key, from, to, inferred });
  };
  preview.proposed_relations.forEach((relation) => {
    addEdge(
      `rel-${relation.temp_id}`,
      relation.source_ref,
      relation.target_ref,
      relation.is_inferred !== false,
    );
  });
  preview.proposed_paths.forEach((path) => {
    path.steps.forEach((step, index) =>
      addEdge(
        `path-${path.temp_id}-${index}`,
        step.source_ref,
        step.target_ref,
        true,
      ),
    );
  });
  preview.proposed_replacements.forEach((replacement) => {
    replacement.replacement_steps.forEach((step, index) => {
      if (step.source_id && !nodeMap.has(step.source_id)) {
        nodeMap.set(step.source_id, {
          id: step.source_id,
          label: step.source_name || step.source_id,
          inferred: false,
        });
      }
      if (step.target_id && !nodeMap.has(step.target_id)) {
        nodeMap.set(step.target_id, {
          id: step.target_id,
          label: step.target_name || step.target_id,
          inferred: false,
        });
      }
      if (step.source_id && step.target_id) {
        addEdge(
          `replacement-${replacement.temp_id}-${index}`,
          step.source_id,
          step.target_id,
          true,
        );
      }
    });
  });

  const others = [...nodeMap.values()].filter(
    (node) => node.id !== itemId,
  );
  const width = 560;
  const height = 280;
  const centerX = width / 2;
  const centerY = height / 2;
  const radiusX = Math.min(220, 120 + others.length * 12);
  const radiusY = Math.min(105, 65 + others.length * 7);
  const positions = new Map<string, { x: number; y: number }>();
  positions.set(itemId, { x: centerX, y: centerY });
  others.forEach((node, index) => {
    const angle =
      -Math.PI / 2 +
      (index / Math.max(1, others.length)) * Math.PI * 2;
    positions.set(node.id, {
      x: centerX + Math.cos(angle) * radiusX,
      y: centerY + Math.sin(angle) * radiusY,
    });
  });

  return (
    <div className="space-y-1.5">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full bg-[var(--bg-canvas)]"
        style={{ borderRadius: 0 }}
        role="img"
        aria-label="整合方案预览"
      >
        <defs>
          <marker
            id={`arrow-${markerId}`}
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="5"
            markerHeight="5"
            orient="auto-start-reverse"
          >
            <path
              d="M 0 0 L 10 5 L 0 10 z"
              fill="var(--text-muted)"
            />
          </marker>
        </defs>
        {edges.map((edge) => {
          const from = positions.get(edge.from);
          const to = positions.get(edge.to);
          if (!from || !to) return null;
          return (
            <line
              key={edge.key}
              x1={from.x}
              y1={from.y}
              x2={to.x}
              y2={to.y}
              stroke="var(--text-muted)"
              strokeWidth={1.5}
              strokeDasharray={
                edge.inferred ? INFERRED_EDGE_DASH : undefined
              }
              markerEnd={`url(#arrow-${markerId})`}
            />
          );
        })}
        {[...nodeMap.values()].map((node) => {
          const point = positions.get(node.id);
          if (!point) return null;
          const isItem = node.id === itemId;
          return (
            <g key={node.id}>
              <circle
                cx={point.x}
                cy={point.y}
                r={isItem ? 45 : 34}
                fill="var(--bg-surface)"
                stroke={
                  isItem
                    ? "var(--color-brand)"
                    : node.inferred
                      ? "var(--status-inferred)"
                      : "var(--status-verified)"
                }
                strokeWidth={isItem ? 2 : 1.5}
                strokeDasharray={
                  node.inferred ? INFERRED_EDGE_DASH : undefined
                }
              />
              <text
                x={point.x}
                y={point.y}
                textAnchor="middle"
                dominantBaseline="middle"
                className="fill-[var(--text-primary)] text-caption"
              >
                {node.label.length > 18
                  ? `${node.label.slice(0, 18)}…`
                  : node.label}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="flex flex-wrap gap-3 text-caption text-muted">
        <span>实线：图谱事实 / 确认事实</span>
        <span>虚线：AI 推断</span>
      </div>
    </div>
  );
}

function ProposalPanel({
  candidate,
  preview,
  selected,
  onToggle,
  onRemove,
}: {
  candidate: KnowledgeCandidate;
  preview: KnowledgeIntegrationPreview;
  selected: Set<string>;
  onToggle: (proposalId: string, checked: boolean) => void;
  onRemove: (proposalId: string) => void;
}) {
  if (preview.mode === "ORPHAN_ONLY") {
    return (
      <p
        className="bg-subtle px-3 py-2 text-caption text-muted"
        style={{ borderRadius: 0 }}
      >
        已标记为仅新增孤岛；确认时不会应用连接建议。
      </p>
    );
  }
  const total =
    preview.proposed_nodes.length +
    preview.proposed_relations.length +
    preview.proposed_paths.length +
    preview.proposed_replacements.length;
  if (total === 0) {
    return (
      <p
        className="bg-subtle px-3 py-2 text-caption text-muted"
        style={{ borderRadius: 0 }}
      >
        本次整合没有可应用的连接建议；确认后将作为孤岛节点或保留直接关系。
      </p>
    );
  }
  const renderRow = (
    key: string,
    label: string,
    description: string | null,
  ) => (
    <div
      key={key}
      className="flex items-start gap-2 px-2 py-1.5 text-caption hover:bg-[var(--bg-canvas)]"
    >
      <input
        type="checkbox"
        checked={selected.has(key)}
        onChange={(event) => onToggle(key, event.target.checked)}
        className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[var(--color-brand)]"
      />
      <div className="min-w-0 flex-1">
        <div className="font-semibold text-primary">{label}</div>
        {description ? (
          <div className="mt-0.5 leading-relaxed text-muted">
            {description}
          </div>
        ) : null}
      </div>
      <button
        type="button"
        onClick={() => onRemove(key)}
        className="shrink-0 rounded-control px-1.5 py-0.5 text-caption text-muted transition-colors hover:bg-surface hover:text-danger"
        aria-label={`移除建议：${label}`}
      >
        移除
      </button>
    </div>
  );
  return (
    <div
      className="space-y-1 bg-subtle p-2"
      style={{ borderRadius: 0 }}
    >
      <div className="flex items-center justify-between gap-2 px-1 text-caption">
        <span className="font-semibold text-secondary">
          整合方案（勾选后确认应用）
        </span>
        <span className="text-muted">
          已选 {selected.size} 项
        </span>
      </div>
      {preview.proposed_nodes.map((node) =>
        renderRow(
          node.temp_id,
          `中间节点：${node.name}`,
          [
            entityTypeLabel(node.entity_type, null),
            node.rationale,
          ]
            .filter(Boolean)
            .join(" · "),
        ),
      )}
      {preview.proposed_relations.map((relation) =>
        renderRow(
          relation.temp_id,
          `关系：${endpointName(
            relation.source_ref,
            preview,
            candidate,
          )} → ${endpointName(
            relation.target_ref,
            preview,
            candidate,
          )}`,
          relationTypeLabel({
            relation_type: relation.relation_type,
            custom_label: relation.custom_label ?? null,
          }),
        ),
      )}
      {preview.proposed_paths.map((path) =>
        renderRow(
          path.temp_id,
          `路径：${path.steps.length} 跳`,
          path.steps
            .map(
              (step) =>
                `${endpointName(
                  step.source_ref,
                  preview,
                  candidate,
                )} → ${endpointName(
                  step.target_ref,
                  preview,
                  candidate,
                )}`,
            )
            .join("；"),
        ),
      )}
      {preview.proposed_replacements.map((replacement) =>
        renderRow(
          replacement.temp_id,
          "关系替代建议",
          replacement.replacement_steps
            .map(
              (step) =>
                `${step.source_name || step.source_id || "?"} → ${
                  step.target_name || step.target_id || "?"
                }`,
            )
            .join("；"),
        ),
      )}
    </div>
  );
}

function EvidenceDetails({
  candidate,
}: {
  candidate: KnowledgeCandidate;
}) {
  const links = candidate.evidence_links.filter(
    (link) => link && (link.quote || link.source_title),
  );
  const references = candidate.references.filter(
    (reference) =>
      reference && (reference.title || reference.url),
  );
  if (links.length === 0 && references.length === 0) return null;
  return (
    <details
      className="bg-subtle px-3 py-2"
      style={{ borderRadius: 0 }}
    >
      <summary className="cursor-pointer text-caption font-semibold text-secondary">
        证据与参考
      </summary>
      <div className="mt-2 space-y-2">
        {links.map((link, index) => {
          const url = safeHttpUrl(link.source_url);
          return (
            <div
              key={`${index}-${link.quote ?? ""}`}
              className="text-caption leading-relaxed text-secondary"
            >
              <p>“{link.quote || "暂无逐字证据"}”</p>
              <p className="text-muted">
                {link.source_title || "来源"}
                {url ? (
                  <a
                    href={url}
                    target="_blank"
                    rel="noreferrer"
                    className="ml-1 text-brand hover:underline"
                  >
                    原文 ↗
                  </a>
                ) : null}
              </p>
            </div>
          );
        })}
        {references.map((reference, index) => {
          const url = safeHttpUrl(reference.url);
          if (!url) return null;
          return (
            <a
              key={`${index}-${reference.url}`}
              href={url}
              target="_blank"
              rel="noreferrer"
              className="block truncate text-caption text-brand hover:underline"
            >
              {reference.title || reference.url} ↗
            </a>
          );
        })}
      </div>
    </details>
  );
}

function PreviewDetails({
  candidate,
  preview,
  selected,
  onToggleProposal,
  onRemoveProposal,
}: {
  candidate: KnowledgeCandidate;
  preview: KnowledgeIntegrationPreview;
  selected: Set<string>;
  onToggleProposal: (
    candidate: KnowledgeCandidate,
    proposalId: string,
    checked: boolean,
  ) => void;
  onRemoveProposal: (
    candidate: KnowledgeCandidate,
    proposalId: string,
  ) => void;
}) {
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-caption font-semibold text-secondary">
          整合方案预览
        </span>
        {preview.warnings?.length ? (
          <span className="text-caption text-muted">
            {preview.warnings[0]}
          </span>
        ) : null}
      </div>
      <IntegrationPreviewGraph
        candidate={candidate}
        preview={preview}
      />
      <ProposalPanel
        candidate={candidate}
        preview={preview}
        selected={selected}
        onToggle={(proposalId, checked) =>
          onToggleProposal(candidate, proposalId, checked)
        }
        onRemove={(proposalId) =>
          onRemoveProposal(candidate, proposalId)
        }
      />
      <EvidenceDetails candidate={candidate} />
    </>
  );
}

function PlacementHint({
  candidate,
}: {
  candidate: KnowledgeCandidate;
}) {
  const canChooseRelations = canConfirm(candidate) || canOrphan(candidate);
  if (candidate.kind === "ENTITY") {
    const anchorNames = candidate.anchor_names;
    const pendingRelationCount = candidate.pending_relation_count;
    if (anchorNames.length > 0) {
      const extra =
        pendingRelationCount > anchorNames.length
          ? canChooseRelations
            ? `，另有 ${
                pendingRelationCount - anchorNames.length
              } 条关系可在卡片内勾选`
            : `，另有 ${
                pendingRelationCount - anchorNames.length
              } 条待入图关系，整合完成后可勾选`
          : "";
      return (
        <span className="mt-1.5 flex items-center gap-1.5 text-caption leading-relaxed text-secondary">
          <span className="inline-block h-1.5 w-1.5 shrink-0 rounded-pill bg-[var(--status-verified)]" />
          <span>
            将连接图谱节点：{anchorNames.join("、")}
            {extra}
          </span>
        </span>
      );
    }
    return (
      <span
        className={`mt-1.5 flex items-center gap-1.5 text-caption ${
          pendingRelationCount > 0
            ? "text-secondary"
            : "text-review"
        }`}
      >
        <span
          className={`inline-block h-1.5 w-1.5 shrink-0 rounded-pill ${
            pendingRelationCount > 0
              ? "bg-[var(--color-brand)]"
              : "bg-[var(--status-review)]"
          }`}
        />
        <span>
          {pendingRelationCount > 0
            ? canChooseRelations
              ? `关联 ${pendingRelationCount} 条待入图关系，可在卡片内勾选随实体入图。`
              : `关联 ${pendingRelationCount} 条待入图关系，整合完成后可勾选随实体入图。`
            : "暂无连接到已有节点的边，确认后将作为孤岛节点。"}
        </span>
      </span>
    );
  }
  const anchors = [
    candidate.source_is_existing
      ? candidate.source_name
      : null,
    candidate.target_is_existing
      ? candidate.target_name
      : null,
  ].filter(Boolean);
  return (
    <span
      className={`mt-1.5 flex items-center gap-1.5 text-caption leading-relaxed ${
        anchors.length > 0 ? "text-secondary" : "text-muted"
      }`}
    >
      <span
        className={`inline-block h-1.5 w-1.5 shrink-0 rounded-pill ${
          anchors.length > 0
            ? "bg-[var(--status-verified)]"
            : "bg-[var(--color-brand)]"
        }`}
      />
      <span>
        {anchors.length > 0
          ? `连接图谱已有节点：${anchors.join("、")}`
          : "关系两端均为待确认新增节点，确认关系时会自动同组确认端点。"}
      </span>
    </span>
  );
}

function TripleText({
  candidate,
}: {
  candidate: KnowledgeCandidate;
}) {
  const srcExisting = candidate.source_is_existing;
  const tgtExisting = candidate.target_is_existing;
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span
        className="atlas-triple-node"
        data-existing={srcExisting}
        title={
          srcExisting ? "图谱已有节点" : "待确认新增节点"
        }
      >
        <span>{candidate.source_name || "?"}</span>
        <span className="text-caption font-normal opacity-75">
          {srcExisting ? "已有" : "新增"}
        </span>
      </span>
      <span className="inline-flex items-center gap-1 px-1 font-mono text-caption font-semibold text-secondary">
        <span className="text-muted">──</span>
        <span className="rounded-chip border border-[var(--border-default)] bg-canvas px-1.5 py-0.5 text-primary">
          {typeLabel(candidate)}
        </span>
        <span className="text-muted">─▶</span>
      </span>
      <span
        className="atlas-triple-node"
        data-existing={tgtExisting}
        title={
          tgtExisting ? "图谱已有节点" : "待确认新增节点"
        }
      >
        <span>{candidate.target_name || "?"}</span>
        <span className="text-caption font-normal opacity-75">
          {tgtExisting ? "已有" : "新增"}
        </span>
      </span>
    </span>
  );
}

function RelationChoice({
  relation,
  admission,
  selected,
  expanded,
  busy,
  relationState,
  onRetry,
  onEdit,
  onReject,
}: {
  relation: KnowledgeCandidate;
  admission: RelationAdmission;
  selected: boolean;
  expanded: boolean;
  busy: boolean;
  relationState: RelationStateApi;
  onRetry: (candidate: KnowledgeCandidate) => void;
  onEdit: (candidate: KnowledgeCandidate) => void;
  onReject: (candidate: KnowledgeCandidate) => void;
}) {
  const status = integrationStatus(relation);
  const meta = integrationMeta(relation);
  const edgeOnly = selected && status !== "READY";
  return (
    <div
      className="border border-[var(--border-default)] bg-surface px-2.5 py-2"
      style={{ borderRadius: 0 }}
    >
      <div className="flex items-start gap-2">
        {admission.selectable ? (
          <input
            type="checkbox"
            checked={selected}
            onChange={(event) =>
              relationState.onToggle(
                relation,
                event.target.checked,
              )
            }
            className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[var(--color-brand)]"
          />
        ) : (
          <span
            className={`mt-1 inline-block h-3 w-3 shrink-0 rounded-[2px] border ${
              admission.selectable
                ? "border-[var(--border-default)]"
                : "border-dashed border-[var(--border-default)]"
            }`}
          />
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-caption font-semibold text-primary">
              {itemTitle(relation)}
            </span>
            <span className="rounded-chip bg-subtle px-1.5 py-0.5 text-caption font-semibold text-secondary">
              {typeLabel(relation)}
            </span>
            <span
              className={`rounded-chip bg-subtle px-1.5 py-0.5 text-caption font-semibold ${
                relation.trust === "FACT"
                  ? "text-verified"
                  : "text-[var(--status-inferred)]"
              }`}
            >
              {relation.trust === "FACT"
                ? "有原文证据"
                : "AI 推断"}
            </span>
            <span
              className={`rounded-chip bg-subtle px-1.5 py-0.5 text-caption font-semibold ${meta.className}`}
            >
              {meta.label}
            </span>
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-caption leading-relaxed">
            <span
              className={
                admission.selectable
                  ? "text-muted"
                  : "text-review"
              }
            >
              {admission.note}
            </span>
            {edgeOnly ? (
              <span className="text-review">
                整合未完成，将仅新增关系
              </span>
            ) : null}
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-1">
          {status === "READY" ? (
            <button
              type="button"
              onClick={() =>
                relationState.onToggleExpand(relation)
              }
              className="rounded-control px-1.5 py-0.5 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
            >
              {expanded ? "收起整合方案" : "查看整合方案"}
            </button>
          ) : null}
          {canRetry(relation) ? (
            <button
              type="button"
              onClick={() => onRetry(relation)}
              disabled={busy}
              className="rounded-control px-1.5 py-0.5 text-caption font-medium text-brand transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:text-muted"
            >
              重试整合
            </button>
          ) : null}
          {canEdit(relation) ? (
            <button
              type="button"
              onClick={() => onEdit(relation)}
              disabled={busy}
              className="rounded-control px-1.5 py-0.5 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
            >
              编辑
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => onReject(relation)}
            disabled={busy}
            className="rounded-control px-1.5 py-0.5 text-caption font-medium text-muted transition-colors hover:bg-subtle hover:text-danger disabled:cursor-not-allowed disabled:text-muted"
          >
            忽略
          </button>
        </div>
      </div>
    </div>
  );
}

function KnowledgeRow({
  candidate,
  items,
  domains,
  busy,
  expanded,
  selected,
  relationState,
  onToggleExpand,
  onToggleProposal,
  onRemoveProposal,
  onAccept,
  onReject,
  onEdit,
  onRetry,
}: {
  candidate: KnowledgeCandidate;
  items: KnowledgeCandidate[];
  domains: SeedDomain[];
  busy: boolean;
  expanded: boolean;
  selected: Set<string>;
  relationState: RelationStateApi;
  onToggleExpand: (candidate: KnowledgeCandidate) => void;
  onToggleProposal: (
    candidate: KnowledgeCandidate,
    proposalId: string,
    checked: boolean,
  ) => void;
  onRemoveProposal: (
    candidate: KnowledgeCandidate,
    proposalId: string,
  ) => void;
  onAccept: (
    candidate: KnowledgeCandidate,
    mode: "INTEGRATE" | "ORPHAN_ONLY",
    acceptedProposalIds: string[],
  ) => void;
  onReject: (candidate: KnowledgeCandidate) => void;
  onEdit: (candidate: KnowledgeCandidate) => void;
  onRetry: (candidate: KnowledgeCandidate) => void;
}) {
  const isEntity = candidate.kind === "ENTITY";
  const status = integrationStatus(candidate);
  const meta = integrationMeta(candidate);
  const preview = candidate.integration?.preview ?? null;
  const previewReady = status === "READY";
  const trust = candidate.trust;
  const hasEvidence = candidate.evidence_quotes.length > 0;
  const inlineIssues = candidate.inline_issues.filter(Boolean);
  const domain = domains.find(
    (item) => item.id === candidate.domain_id,
  );
  const domainLabel = `${
    candidate.domain_name || domain?.name || "未知领域"
  }${domain?.is_active === false ? "（已停用）" : ""}`;
  const attachedRelations = isEntity
    ? relationsForEntity(candidate, items)
    : [];
  const showRelationChoices =
    isEntity &&
    attachedRelations.length > 0 &&
    (canConfirm(candidate) || canOrphan(candidate));
  const selectedRelationCount = showRelationChoices
    ? attachedRelations.filter((relation) => {
        const admission = relationState.admission(
          relation,
          candidate,
        );
        return (
          admission.selectable &&
          relationState.isSelected(relation, candidate)
        );
      }).length
    : 0;

  return (
    <article
      className="atlas-staging-row block px-5 py-4"
      data-selected={expanded ? "true" : "false"}
    >
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-12 lg:items-start lg:gap-6">
        <div className="flex items-start gap-3 lg:col-span-7">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-body font-bold tracking-tight text-primary">
                {itemTitle(candidate)}
              </span>
              <span
                className="rounded-chip px-2 py-0.5 text-caption font-semibold"
                style={
                  isEntity
                    ? entityBadgeStyle(candidate.entity_type)
                    : {
                        backgroundColor: "var(--bg-subtle)",
                        color: "var(--text-secondary)",
                      }
                }
              >
                {typeLabel(candidate)}
              </span>
              <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption text-muted">
                {isEntity ? "实体" : "关系"}
              </span>
              <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption text-muted">
                {domainLabel}
              </span>
            </div>
            {isEntity ? (
              <div className="mt-1 space-y-0.5 text-caption leading-relaxed text-secondary">
                {candidate.custom_definition ? (
                  <p>{candidate.custom_definition}</p>
                ) : null}
                {candidate.aliases.length > 0 ? (
                  <p className="text-muted">
                    别名：{candidate.aliases.join("、")}
                  </p>
                ) : null}
              </div>
            ) : (
              <div className="mt-1">
                <TripleText candidate={candidate} />
              </div>
            )}
            <PlacementHint candidate={candidate} />
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              <Badge className={meta.className}>
                {meta.label}
              </Badge>
              <Badge
                className={
                  trust === "FACT"
                    ? "text-verified"
                    : "text-[var(--status-inferred)]"
                }
              >
                {trust === "FACT" ? "有原文证据" : "AI 推断"}
              </Badge>
            </div>
            {inlineIssues.length > 0 ? (
              <div
                className="mt-1.5 space-y-1 bg-subtle px-3 py-2 text-caption leading-relaxed text-review"
                style={{ borderRadius: 0 }}
              >
                {inlineIssues.map((issue) => (
                  <p key={issue}>{issue}</p>
                ))}
              </div>
            ) : null}
          </div>
        </div>
        <div className="space-y-2 pl-0 lg:col-span-5">
          {hasEvidence ? (
            <div
              className="atlas-quote-block"
              style={{ borderRadius: 0 }}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-caption font-semibold text-muted">
                  原文依据
                </span>
                <span className="font-mono text-caption text-muted">
                  {candidate.evidence_count} 条证据
                </span>
              </div>
              <p className="mt-1 line-clamp-2 font-serif text-caption leading-relaxed text-secondary">
                {candidate.evidence_quotes[0]}
              </p>
            </div>
          ) : (
            <div
              className="flex items-center justify-between gap-2 border border-dashed border-[var(--border-default)] px-3 py-2 text-caption text-muted"
              style={{ borderRadius: 0 }}
            >
              <span>暂无逐字证据摘要</span>
              <span className="font-mono text-caption">
                {candidate.evidence_count} 条证据
              </span>
            </div>
          )}
          {!previewReady ? (
            <div
              className={`space-y-1 bg-subtle px-3 py-2 text-caption leading-relaxed ${
                status === "FAILED"
                  ? "text-danger"
                  : "text-muted"
              }`}
              style={{ borderRadius: 0 }}
            >
              <p>
                {status === "FAILED"
                  ? candidate.integration?.error_message ||
                    "整合失败，可重试或仅新增孤岛。"
                  : status === "NOT_STARTED"
                    ? "等待生成整合方案；完成后可查看连接建议。"
                    : "正在生成整合方案；完成后可查看连接建议。"}
              </p>
              <p
                className={
                  status === "FAILED" ? "text-muted" : ""
                }
              >
                {trust === "FACT"
                  ? `已绑定 ${candidate.evidence_count} 条逐字证据。`
                  : "当前没有可用的逐字证据。"}
              </p>
            </div>
          ) : null}
          {showRelationChoices ? (
            <div
              className="space-y-1.5 bg-subtle p-2"
              style={{ borderRadius: 0 }}
            >
              <div className="flex items-center justify-between gap-2 px-1 text-caption">
                <span className="font-semibold text-secondary">
                  随实体入图的关系（可选）
                </span>
                <span className="text-muted">
                  已选 {selectedRelationCount}/
                  {attachedRelations.length} 条
                </span>
              </div>
              {attachedRelations.map((relation) => (
                <RelationChoice
                  key={itemKey(relation)}
                  relation={relation}
                  admission={relationState.admission(
                    relation,
                    candidate,
                  )}
                  selected={relationState.isSelected(
                    relation,
                    candidate,
                  )}
                  expanded={relationState.isExpanded(relation)}
                  busy={busy}
                  relationState={relationState}
                  onRetry={onRetry}
                  onEdit={onEdit}
                  onReject={onReject}
                />
              ))}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            {status === "READY" ? (
              <button
                type="button"
                onClick={() => onToggleExpand(candidate)}
                className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
              >
                {expanded ? "收起整合方案" : "查看整合方案"}
              </button>
            ) : null}
            {canRetry(candidate) ? (
              <button
                type="button"
                onClick={() => onRetry(candidate)}
                disabled={busy}
                className="rounded-control px-2.5 py-1 text-caption font-medium text-brand transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:text-muted"
              >
                重试整合
              </button>
            ) : null}
            {canOrphan(candidate) ? (
              <button
                type="button"
                onClick={() =>
                  onAccept(candidate, "ORPHAN_ONLY", [])
                }
                disabled={busy}
                className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
              >
                仅新增孤岛
              </button>
            ) : null}
            {canEdit(candidate) ? (
              <button
                type="button"
                onClick={() => onEdit(candidate)}
                disabled={busy}
                className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary disabled:cursor-not-allowed disabled:text-muted"
              >
                编辑
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => onReject(candidate)}
              disabled={busy}
              className="rounded-control px-2.5 py-1 text-caption font-medium text-muted transition-colors hover:bg-subtle hover:text-danger disabled:cursor-not-allowed disabled:text-muted"
            >
              忽略
            </button>
            {canConfirm(candidate) ? (
              <button
                type="button"
                onClick={() => {
                  const mode =
                    preview?.mode === "ORPHAN_ONLY"
                      ? "ORPHAN_ONLY"
                      : "INTEGRATE";
                  onAccept(
                    candidate,
                    mode,
                    mode === "ORPHAN_ONLY"
                      ? []
                      : [...selected],
                  );
                }}
                disabled={busy}
                className="rounded-control bg-brand px-3 py-1 text-caption font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50"
              >
                确认加入
              </button>
            ) : null}
          </div>
        </div>
      </div>
      {expanded && previewReady && preview ? (
        <div className="mt-3 space-y-3 border-t border-[var(--border-default)] pt-3">
          <PreviewDetails
            candidate={candidate}
            preview={preview}
            selected={selected}
            onToggleProposal={onToggleProposal}
            onRemoveProposal={onRemoveProposal}
          />
        </div>
      ) : null}
    </article>
  );
}

function RelationPreviewSection({
  relation,
  selected,
  onToggleProposal,
  onRemoveProposal,
  onCollapse,
}: {
  relation: KnowledgeCandidate;
  selected: Set<string>;
  onToggleProposal: (
    candidate: KnowledgeCandidate,
    proposalId: string,
    checked: boolean,
  ) => void;
  onRemoveProposal: (
    candidate: KnowledgeCandidate,
    proposalId: string,
  ) => void;
  onCollapse: (candidate: KnowledgeCandidate) => void;
}) {
  const preview = relation.integration?.preview ?? null;
  if (!preview) return null;
  return (
    <section
      className="atlas-staging-group"
      style={{ borderRadius: 0 }}
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-default)] bg-subtle px-5 py-3">
        <div className="flex items-center gap-2.5">
          <h3 className="text-body font-bold text-primary">
            关系整合方案
          </h3>
          <span className="rounded-pill border border-[var(--border-default)] bg-surface px-2 py-0.5 font-mono text-caption text-secondary">
            {itemTitle(relation)}
          </span>
        </div>
        <button
          type="button"
          onClick={() => onCollapse(relation)}
          className="rounded-control px-2.5 py-1 text-caption font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary"
        >
          收起整合方案
        </button>
      </header>
      <div className="space-y-3 px-5 py-4">
        <PreviewDetails
          candidate={relation}
          preview={preview}
          selected={selected}
          onToggleProposal={onToggleProposal}
          onRemoveProposal={onRemoveProposal}
        />
      </div>
    </section>
  );
}

function StagingGroup({
  title,
  subtitle,
  count,
  children,
}: {
  title: string;
  subtitle: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <section
      className="atlas-staging-group"
      style={{ borderRadius: 0 }}
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-default)] bg-subtle px-5 py-3">
        <div className="flex items-center gap-2.5">
          <h3 className="text-body font-bold text-primary">
            {title}
          </h3>
          <span className="rounded-pill border border-[var(--border-default)] bg-surface px-2 py-0.5 font-mono text-caption text-secondary">
            {count}
          </span>
        </div>
        <span className="text-caption text-muted">{subtitle}</span>
      </header>
      <div className="divide-y divide-[var(--border-default)]">
        {children}
      </div>
    </section>
  );
}

export function KnowledgeCandidates({
  domains,
  domainId,
  onDomainChange,
}: {
  domains: SeedDomain[];
  domainId: string | null;
  onDomainChange: (domainId: string | null) => void;
}) {
  /* The list is global by default; ``domainId`` is an optional filter. */
  const query = useKnowledgeCandidates(domainId);
  const accept = useAcceptKnowledgeCandidates();
  const reject = useRejectKnowledgeCandidates();
  const patch = usePatchKnowledgeCandidate();
  const retry = useRetryKnowledgeIntegration();
  const { showToast } = useToast();
  const [editing, setEditing] =
    useState<KnowledgeCandidate | null>(null);
  const [ignoring, setIgnoring] =
    useState<KnowledgeCandidate | null>(null);
  const [expandedKeys, setExpandedKeys] = useState<Set<string>>(
    new Set(),
  );
  const [proposalSelections, setProposalSelections] = useState<
    Record<string, ProposalSelectionState>
  >({});
  const [relationChoices, setRelationChoices] = useState<
    Record<string, boolean>
  >({});

  const items = query.data?.items ?? [];
  const entities = items.filter(
    (item) => item.kind === "ENTITY",
  );
  const standalone = standaloneRelations(items);
  const counts = {
    entities: entities.length,
    relations: items.filter((item) => item.kind === "RELATION")
      .length,
    ready: items.filter((item) => canConfirm(item)).length,
    running: items.filter((item) =>
      ["RUNNING", "REINTEGRATING"].includes(
        integrationStatus(item),
      ),
    ).length,
    failed: items.filter(
      (item) => integrationStatus(item) === "FAILED",
    ).length,
  };
  const busy =
    accept.isPending ||
    reject.isPending ||
    patch.isPending ||
    retry.isPending;

  const selectionFor = (candidate: KnowledgeCandidate) => {
    const signature = previewSignature(candidate);
    const entry = proposalSelections[itemKey(candidate)];
    if (entry && entry.signature === signature) {
      return new Set(entry.selected);
    }
    return defaultSelection(
      candidate.integration?.preview ?? null,
    );
  };

  const updateSelection = (
    candidate: KnowledgeCandidate,
    selected: Set<string>,
  ) => {
    setProposalSelections((current) => ({
      ...current,
      [itemKey(candidate)]: {
        signature: previewSignature(candidate),
        selected: [...selected],
      },
    }));
  };

  const toggleProposal = (
    candidate: KnowledgeCandidate,
    proposalId: string,
    checked: boolean,
  ) => {
    const next = selectionFor(candidate);
    if (checked) next.add(proposalId);
    else next.delete(proposalId);
    updateSelection(candidate, next);
  };

  const toggleExpanded = (candidate: KnowledgeCandidate) => {
    const key = itemKey(candidate);
    setExpandedKeys((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const relationSelected = (
    relation: KnowledgeCandidate,
    entity: KnowledgeCandidate,
  ) => {
    const admission = relationAdmission(
      relation,
      entity.id,
      items,
    );
    if (!admission.selectable) return false;
    const key = itemKey(relation);
    return key in relationChoices
      ? relationChoices[key]
      : admission.defaultSelected;
  };

  const setRelationChoice = (
    relation: KnowledgeCandidate,
    checked: boolean,
  ) => {
    setRelationChoices((current) => ({
      ...current,
      [itemKey(relation)]: checked,
    }));
  };

  const selectedRelationsForEntity = (
    entity: KnowledgeCandidate,
  ) =>
    relationsForEntity(entity, items).filter(
      (relation) =>
        relationAdmission(relation, entity.id, items)
          .selectable && relationSelected(relation, entity),
    );

  const relationState: RelationStateApi = {
    isSelected: relationSelected,
    admission: (relation, entity) =>
      relationAdmission(relation, entity.id, items),
    onToggle: setRelationChoice,
    isExpanded: (relation) =>
      expandedKeys.has(itemKey(relation)),
    onToggleExpand: toggleExpanded,
  };

  const acceptItem = async (
    candidate: KnowledgeCandidate,
    mode: "INTEGRATE" | "ORPHAN_ONLY",
    acceptedProposalIds: string[],
  ) => {
    if (!candidate.domain_id) return;
    const extraRelations =
      candidate.kind === "ENTITY"
        ? selectedRelationsForEntity(candidate)
        : [];
    const pendingEntitiesById = new Map(
      items
        .filter((item) => item.kind === "ENTITY")
        .map((item) => [item.id, item]),
    );
    const entityIds: string[] = [];
    const relationIds: string[] = [];
    const decisions: KnowledgeItemDecision[] = [];
    const decisionKeys = new Set<string>();
    const addDecision = (
      item: KnowledgeCandidate,
      itemMode: "INTEGRATE" | "ORPHAN_ONLY",
      accepted: string[],
    ) => {
      const key = itemKey(item);
      if (decisionKeys.has(key)) return;
      decisionKeys.add(key);
      decisions.push({
        item_type: item.kind,
        item_id: item.id,
        mode: itemMode,
        accepted_proposal_ids:
          itemMode === "ORPHAN_ONLY" ? [] : accepted,
      });
      if (item.kind === "ENTITY") entityIds.push(item.id);
      else relationIds.push(item.id);
    };
    addDecision(candidate, mode, acceptedProposalIds);
    const addedEndpointIds = new Set<string>();
    for (const relation of extraRelations) {
      const relationPreview =
        relation.integration?.preview ?? null;
      const relationMode =
        integrationStatus(relation) === "READY" &&
        relationPreview &&
        relationPreview.mode !== "ORPHAN_ONLY"
          ? "INTEGRATE"
          : "ORPHAN_ONLY";
      addDecision(
        relation,
        relationMode,
        relationMode === "INTEGRATE"
          ? [...selectionFor(relation)]
          : [],
      );
      // The endpoint may belong to another judgment batch; the backend then
      // refuses implicit co-confirmation. Include it explicitly as an
      // orphan-only entity so selecting the relation is actionable.
      for (const endpointId of [
        relation.source_entity_id,
        relation.target_entity_id,
      ]) {
        if (
          !endpointId ||
          endpointId === candidate.id ||
          addedEndpointIds.has(endpointId) ||
          entityIds.includes(endpointId)
        ) {
          continue;
        }
        const endpoint = pendingEntitiesById.get(endpointId);
        if (!endpoint) continue;
        addDecision(endpoint, "ORPHAN_ONLY", []);
        addedEndpointIds.add(endpointId);
      }
    }
    try {
      const result = await accept.mutateAsync({
        domainId: candidate.domain_id,
        payload: {
          entity_ids: entityIds,
          relation_ids: relationIds,
          decisions,
        },
      });
      const extras = [
        extraRelations.length > 0
          ? `随实体入图 ${extraRelations.length} 条关系`
          : "",
        addedEndpointIds.size > 0
          ? `同时新增 ${addedEndpointIds.size} 个关系端点`
          : "",
        result.co_proposed_entity_ids.length > 0
          ? `同组确认 ${result.co_proposed_entity_ids.length} 个端点`
          : "",
        result.bridge_entity_count > 0
          ? `${result.bridge_entity_count} 个孤岛已提交图谱补全`
          : "",
      ].filter(Boolean);
      showToast(
        `已确认【${itemTitle(candidate)}】加入图谱${
          extras.length ? `；${extras.join("；")}` : ""
        }。`,
        "success",
      );
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const rejectCandidate = async (
    candidate: KnowledgeCandidate,
  ) => {
    if (!candidate.domain_id) return;
    const result = await reject.mutateAsync({
      domainId: candidate.domain_id,
      payload: {
        entity_ids:
          candidate.kind === "ENTITY" ? [candidate.id] : [],
        relation_ids:
          candidate.kind === "RELATION" ? [candidate.id] : [],
      },
    });
    setIgnoring(null);
    showToast(
      `已忽略候选；删除 ${result.rejected_entity_ids.length} 个实体、${result.rejected_relation_ids.length} 条关系。`,
      "info",
    );
  };

  const saveCandidate = async (
    candidate: KnowledgeCandidate,
    payload: KnowledgeCandidatePatchInput,
  ) => {
    const updated = await patch.mutateAsync({
      itemType: candidate.kind,
      itemId: candidate.id,
      payload,
    });
    setEditing(null);
    showToast(
      `候选【${itemTitle(candidate)}】已保存${
        updated.integration?.status === "REINTEGRATING"
          ? "，正在重新生成整合方案。"
          : "。"
      }`,
      "success",
    );
  };

  const retryCandidate = async (
    candidate: KnowledgeCandidate,
  ) => {
    try {
      await retry.mutateAsync({
        itemType: candidate.kind,
        itemId: candidate.id,
      });
      showToast("已重新提交整合任务。", "info");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const removeProposal = async (
    candidate: KnowledgeCandidate,
    proposalId: string,
  ) => {
    const preview = candidate.integration?.preview ?? null;
    if (!preview) return;
    const nodeRemoved = preview.proposed_nodes.some(
      (node) => node.temp_id === proposalId,
    );
    const next: KnowledgeIntegrationPreview = {
      ...preview,
      proposed_nodes: preview.proposed_nodes.filter(
        (node) => node.temp_id !== proposalId,
      ),
      proposed_relations: preview.proposed_relations.filter(
        (relation) =>
          relation.temp_id !== proposalId &&
          !(
            nodeRemoved &&
            (relation.source_ref === proposalId ||
              relation.target_ref === proposalId)
          ),
      ),
      proposed_paths: preview.proposed_paths.filter((path) => {
        if (path.temp_id === proposalId) return false;
        if (!nodeRemoved) return true;
        return !path.steps.some(
          (step) =>
            step.source_ref === proposalId ||
            step.target_ref === proposalId,
        );
      }),
      proposed_replacements:
        preview.proposed_replacements.filter(
          (replacement) =>
            replacement.temp_id !== proposalId,
        ),
    };
    try {
      await patch.mutateAsync({
        itemType: candidate.kind,
        itemId: candidate.id,
        payload: { integration_preview: next },
      });
      showToast("整合方案已更新。", "success");
    } catch (error) {
      showToast(errorMessage(error), "error");
    }
  };

  const expandedRelationMap = new Map<
    string,
    KnowledgeCandidate
  >();
  entities.forEach((entity) => {
    relationsForEntity(entity, items).forEach((relation) => {
      if (!expandedKeys.has(itemKey(relation))) return;
      if (!canConfirm(relation)) return;
      if (!relation.integration?.preview) return;
      expandedRelationMap.set(itemKey(relation), relation);
    });
  });

  const intro = (
    <p className="text-caption leading-relaxed text-muted">
      对话与信源抽取产生的知识先进入这里；整合完成前只展示基础信息，完成后可查看连接方案。确认以实体为单位，实体关联的待入图关系可在卡片内勾选一并写入图谱。
    </p>
  );

  if (domains.length === 0) {
    return (
      <div className="space-y-4">
        {intro}
        <div className="atlas-card p-6">
          <p className="text-body font-semibold text-primary">
            尚无关注领域
          </p>
          <p className="mt-1 text-caption text-muted">
            创建领域并订阅信源后，抽取出的知识会先进入这里等待确认。
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {intro}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <select
          value={domainId ?? ""}
          onChange={(event) =>
            onDomainChange(event.target.value || null)
          }
          aria-label="筛选领域"
          className="rounded-control border border-[var(--border-default)] bg-surface px-3 py-1.5 text-body font-medium text-primary"
        >
          <option value="">全部领域</option>
          {domains.map((domain) => (
            <option key={domain.id} value={domain.id}>
              {domain.name}
              {domain.is_active ? "" : "（已停用）"}
            </option>
          ))}
        </select>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-caption text-muted">
          <span>
            实体{" "}
            <b className="font-mono text-primary">
              {counts.entities}
            </b>
          </span>
          <span>
            关系{" "}
            <b className="font-mono text-primary">
              {counts.relations}
            </b>
          </span>
          <span>
            待确认{" "}
            <b className="font-mono text-verified">
              {counts.ready}
            </b>
          </span>
          <span>
            整合中{" "}
            <b className="font-mono text-brand">
              {counts.running}
            </b>
          </span>
          <span>
            失败{" "}
            <b className="font-mono text-danger">
              {counts.failed}
            </b>
          </span>
        </div>
      </div>

      {query.isLoading ? (
        <p className="py-8 text-body text-secondary">
          正在加载知识候选…
        </p>
      ) : query.isError ? (
        <div className="atlas-card p-6">
          <p className="text-body text-danger">
            {errorMessage(query.error)}
          </p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="mt-2 text-body font-medium text-brand hover:underline"
          >
            重试
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="atlas-card p-6">
          <p className="text-body font-semibold text-primary">
            {domainId ? "当前领域暂无待确认知识" : "暂无待确认知识"}
          </p>
          <p className="mt-1 text-caption leading-relaxed text-muted">
            这不一定是机制故障：候选需要先有领域相关的新内容被抓取并完成抽取分析；如果领域卡片显示“待分析”内容，可点击“采集并分析”。与领域无关的内容会被相关性过滤跳过。
          </p>
        </div>
      ) : (
        <div className="space-y-5">
          {entities.length > 0 ? (
            <StagingGroup
              title="待入图实体 · Nodes"
              subtitle="确认实体时勾选随之入图的关系"
              count={entities.length}
            >
              {entities.map((candidate) => (
                <KnowledgeRow
                  key={itemKey(candidate)}
                  candidate={candidate}
                  items={items}
                  domains={domains}
                  busy={busy}
                  expanded={expandedKeys.has(
                    itemKey(candidate),
                  )}
                  selected={selectionFor(candidate)}
                  relationState={relationState}
                  onToggleExpand={toggleExpanded}
                  onToggleProposal={toggleProposal}
                  onRemoveProposal={(item, proposalId) =>
                    void removeProposal(item, proposalId)
                  }
                  onAccept={(item, mode, ids) =>
                    void acceptItem(item, mode, ids)
                  }
                  onReject={(item) => {
                    setIgnoring(item);
                  }}
                  onEdit={setEditing}
                  onRetry={(item) => void retryCandidate(item)}
                />
              ))}
            </StagingGroup>
          ) : null}
          {[...expandedRelationMap.values()].map(
            (relation) => (
              <RelationPreviewSection
                key={itemKey(relation)}
                relation={relation}
                selected={selectionFor(relation)}
                onToggleProposal={toggleProposal}
                onRemoveProposal={(item, proposalId) =>
                  void removeProposal(item, proposalId)
                }
                onCollapse={toggleExpanded}
              />
            ),
          )}
          {standalone.length > 0 ? (
            <StagingGroup
              title="独立待入图关系 · Edges"
              subtitle="两端均已在图谱中，无待确认实体可挂靠"
              count={standalone.length}
            >
              {standalone.map((candidate) => (
                <KnowledgeRow
                  key={itemKey(candidate)}
                  candidate={candidate}
                  items={items}
                  domains={domains}
                  busy={busy}
                  expanded={expandedKeys.has(
                    itemKey(candidate),
                  )}
                  selected={selectionFor(candidate)}
                  relationState={relationState}
                  onToggleExpand={toggleExpanded}
                  onToggleProposal={toggleProposal}
                  onRemoveProposal={(item, proposalId) =>
                    void removeProposal(item, proposalId)
                  }
                  onAccept={(item, mode, ids) =>
                    void acceptItem(item, mode, ids)
                  }
                  onReject={(item) => {
                    setIgnoring(item);
                  }}
                  onEdit={setEditing}
                  onRetry={(item) => void retryCandidate(item)}
                />
              ))}
            </StagingGroup>
          ) : null}
        </div>
      )}

      {editing ? (
        <EditKnowledgeModal
          key={`${editing.kind}:${editing.id}`}
          candidate={editing}
          busy={patch.isPending}
          onClose={() => setEditing(null)}
          onSave={(payload) => saveCandidate(editing, payload)}
        />
      ) : null}

      {ignoring ? (
        <IgnoreKnowledgeModal
          key={`${ignoring.kind}:${ignoring.id}`}
          candidate={ignoring}
          busy={reject.isPending}
          onClose={() => setIgnoring(null)}
          onConfirm={() => rejectCandidate(ignoring)}
        />
      ) : null}
    </div>
  );
}
