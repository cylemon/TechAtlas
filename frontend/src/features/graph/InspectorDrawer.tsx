import { useEffect, useState, type ReactNode } from "react";

import { useToast } from "../../components/Toast";
import type {
  EntityDetail,
  EvidenceLinkDetail,
  GraphEntityPatchInput,
  GraphRelationPatchInput,
  RelationDetail,
  RelationSummary,
  SourceBrief,
} from "../../lib/types";
import { formatSourceTime } from "../sources/sourceFormat";
import {
  EntityEditForm,
  RelationEditForm,
} from "./GraphEditForm";
import {
  entityTypeDescription,
  entityTypeDisplay,
  proposedByDescription,
  relationTypeLabel,
  shouldShowAiInferred,
} from "./graphLabels";
import {
  useToggleSourceFavorite,
  useUpdateGraphEntity,
  useUpdateGraphRelation,
} from "./queries";

const SOURCE_KIND_LABELS: Record<string, string> = {
  ARXIV: "arXiv 论文流",
  SEMANTIC_SCHOLAR: "Semantic Scholar",
  RSS_ATOM: "RSS / Atom",
  GITHUB_TOPIC: "GitHub 动态",
  WEB_MONITOR: "网页监控",
  WEB_PAGE: "检索网页",
  USER_DIALOGUE: "对话投喂",
};

function sourceKindLabel(kind: string): string {
  return SOURCE_KIND_LABELS[kind] ?? kind;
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

function formatEntityDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

function SectionTitle({ children }: { children: ReactNode }) {
  return (
    <h3 className="text-caption font-semibold text-secondary">
      {children}
    </h3>
  );
}

function OverviewRow({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="grid grid-cols-[72px_1fr] gap-3">
      <dt className="text-caption text-muted">{label}</dt>
      <dd className="text-caption leading-relaxed text-secondary">
        {children}
      </dd>
    </div>
  );
}

function relationSummary(detail: EntityDetail): string {
  const relations = detail.relations;
  if (relations.length === 0) {
    return "暂未与图谱中的其他节点建立关系。";
  }
  const entityId = detail.entity.id;
  const otherIds = new Set<string>();
  let outgoing = 0;
  let inferred = 0;
  for (const relation of relations) {
    const outgoingRelation = relation.source_entity_id === entityId;
    if (outgoingRelation) outgoing += 1;
    if (relation.is_inferred) inferred += 1;
    otherIds.add(
      outgoingRelation
        ? relation.target_entity_id
        : relation.source_entity_id,
    );
  }
  const incoming = relations.length - outgoing;
  const inferredNote =
    inferred > 0 ? `，其中 ${inferred} 条为推断关系` : "";
  return `与 ${otherIds.size} 个节点相连，共 ${relations.length} 条关系（指向 ${outgoing} 条 · 被指向 ${incoming} 条${inferredNote}）。`;
}

function ProvenanceBlock({
  proposedBy,
  isInferred,
  rationale,
}: {
  proposedBy: string;
  isInferred: boolean;
  rationale: string | null;
}) {
  return (
    <div className="space-y-1.5 rounded-panel bg-subtle p-3.5">
      <div className="text-caption font-semibold text-secondary">
        来源
      </div>
      <p className="text-caption leading-relaxed text-secondary">
        {proposedByDescription(proposedBy, isInferred)}
      </p>
      {isInferred ? (
        <div className="space-y-1 pt-1.5">
          <div className="text-caption font-semibold text-secondary">
            推断依据
          </div>
          <p className="text-caption leading-relaxed text-secondary">
            {rationale || "未记录推断依据。"}
          </p>
        </div>
      ) : null}
    </div>
  );
}

function RetentionBar({
  source,
  onToggleFavorite,
  pending,
  hasUrl,
}: {
  source: SourceBrief;
  onToggleFavorite: (source: SourceBrief, saved: boolean) => void;
  pending: boolean;
  hasUrl: boolean;
}) {
  if (source.retention_state === "EXCERPT_PURGED") {
    return (
      <div className="flex items-center justify-between gap-3 border-t border-[var(--border-default)] pt-2">
        <span className="text-caption text-muted">
          {source.saved_by_user ? "已收藏；" : ""}
          原文片段已归档
          {hasUrl ? "，可访问原链接" : ""}
        </span>
        {source.saved_by_user ? (
          <button
            type="button"
            disabled={pending}
            onClick={() => onToggleFavorite(source, false)}
            className="shrink-0 text-caption font-medium text-brand hover:underline disabled:cursor-not-allowed disabled:text-muted"
          >
            {pending ? "处理中…" : "取消收藏"}
          </button>
        ) : null}
      </div>
    );
  }

  const saved = source.saved_by_user;
  return (
    <div className="flex items-center justify-between gap-3 border-t border-[var(--border-default)] pt-2">
      <span
        className="text-caption text-muted"
        title="原文片段仅保存在本机。含证据引用的来源不参与 30 天归档；收藏可在证据失效后继续保留原文片段。"
      >
        {saved ? "已收藏 · 原文片段长期保留" : "原文片段保存在本机"}
      </span>
      <button
        type="button"
        disabled={pending}
        onClick={() => onToggleFavorite(source, !saved)}
        className="shrink-0 text-caption font-medium text-brand hover:underline disabled:cursor-not-allowed disabled:text-muted"
      >
        {pending ? "处理中…" : saved ? "取消收藏" : "收藏原文片段"}
      </button>
    </div>
  );
}

function EvidenceList({
  links,
  onToggleFavorite,
  pendingSourceId,
}: {
  links: EvidenceLinkDetail[];
  onToggleFavorite: (source: SourceBrief, saved: boolean) => void;
  pendingSourceId: string | null;
}) {
  if (links.length === 0) {
    return (
      <p className="text-caption text-muted">暂无证据绑定。</p>
    );
  }
  return (
    <div className="space-y-2.5">
      {links.map((link) => {
        const url =
          safeHttpUrl(link.source?.url) ??
          safeHttpUrl(link.verification_url);
        return (
          <div
            key={link.id}
            className="space-y-2 rounded-panel bg-subtle p-3.5"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="truncate text-body font-semibold text-primary">
                  {link.source?.title || "未命名来源"}
                </div>
                <div className="text-caption text-muted">
                  {link.source
                    ? sourceKindLabel(link.source.source_kind)
                    : "来源未知"}
                  {link.source?.published_at
                    ? ` · ${formatSourceTime(link.source.published_at)}`
                    : ""}
                </div>
              </div>
              {url ? (
                <a
                  href={url}
                  target="_blank"
                  rel="noreferrer"
                  className="shrink-0 text-caption font-medium text-brand hover:underline"
                >
                  查看原文 ↗
                </a>
              ) : null}
            </div>
            {link.evidence_quote ? (
              <blockquote className="border-l-2 border-[var(--border-default)] pl-2.5 text-caption leading-relaxed text-secondary">
                {link.evidence_quote}
              </blockquote>
            ) : null}
            {link.source ? (
              <RetentionBar
                source={link.source}
                onToggleFavorite={onToggleFavorite}
                pending={pendingSourceId === link.source.id}
                hasUrl={Boolean(safeHttpUrl(link.source.url))}
              />
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function RelationRow({
  relation,
  currentEntityId,
  onClick,
}: {
  relation: RelationSummary;
  currentEntityId: string;
  onClick: () => void;
}) {
  const outgoing = relation.source_entity_id === currentEntityId;
  const otherName = outgoing
    ? relation.target_name
    : relation.source_name;
  const label = relationTypeLabel(relation);
  const inferredVisible = shouldShowAiInferred(
    relation.is_inferred,
    relation.proposed_by,
  );
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-center justify-between gap-3 rounded-control bg-subtle px-3 py-2 text-left transition-colors hover:bg-[var(--bg-canvas)]"
    >
      <span className="min-w-0">
        <span className="block truncate text-body text-primary">
          {outgoing ? (
            <>
              <span className="font-semibold text-brand">{label}</span>
              <span className="mx-1.5 text-muted">→</span>
              {otherName || "未知实体"}
            </>
          ) : (
            <>
              {otherName || "未知实体"}
              <span className="mx-1.5 text-muted">→</span>
              <span className="font-semibold text-brand">{label}</span>
              <span className="mx-1.5 text-muted">→</span>
              本节点
            </>
          )}
        </span>
        <span className="text-caption text-muted">
          {outgoing ? "由本节点发出" : "指向本节点"}
          {relation.is_inferred
            ? inferredVisible
              ? " · AI 推断"
              : " · 用户提议"
            : ""}
        </span>
      </span>
      <span className="shrink-0 text-caption text-muted">
        {relation.is_inferred
          ? inferredVisible
            ? "AI"
            : "用户"
          : "事实"}
      </span>
    </button>
  );
}

function EntityDetailBody({
  detail,
  onSelectRelation,
  onToggleFavorite,
  pendingSourceId,
}: {
  detail: EntityDetail;
  onSelectRelation: (relationId: string) => void;
  onToggleFavorite: (source: SourceBrief, saved: boolean) => void;
  pendingSourceId: string | null;
}) {
  const entity = detail.entity;
  return (
    <div className="space-y-4">
      {shouldShowAiInferred(
        entity.is_inferred,
        entity.proposed_by,
      ) ? (
        <div className="flex items-center">
          <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold text-[var(--status-inferred)]">
            AI 推断
          </span>
        </div>
      ) : null}

      <dl className="space-y-2 rounded-panel bg-subtle p-3.5">
        <OverviewRow label="节点类型">
          {entityTypeDisplay(entity)}
        </OverviewRow>
        <OverviewRow label="类型说明">
          {entityTypeDescription(entity)}
        </OverviewRow>
        <OverviewRow label="所属领域">
          {detail.domain.name}
        </OverviewRow>
        <OverviewRow label="图谱关系">
          {relationSummary(detail)}
        </OverviewRow>
        <OverviewRow label="收录时间">
          {formatEntityDate(entity.created_at)}
        </OverviewRow>
      </dl>

      {entity.custom_definition ? (
        <section className="space-y-2">
          <SectionTitle>节点说明</SectionTitle>
          <p className="text-caption leading-relaxed text-secondary">
            {entity.custom_definition}
          </p>
        </section>
      ) : null}

      <section className="space-y-2">
        <SectionTitle>关联关系</SectionTitle>
        {detail.relations.length === 0 ? (
          <p className="text-caption text-muted">暂无连边。</p>
        ) : (
          <div className="space-y-1.5">
            {detail.relations.map((relation) => (
              <RelationRow
                key={relation.id}
                relation={relation}
                currentEntityId={entity.id}
                onClick={() => onSelectRelation(relation.id)}
              />
            ))}
          </div>
        )}
      </section>

      <section className="space-y-2">
        <SectionTitle>证据与来源</SectionTitle>
        <ProvenanceBlock
          proposedBy={entity.proposed_by}
          isInferred={entity.is_inferred}
          rationale={entity.inference_rationale}
        />
        {detail.evidence_links.length === 0 ? (
          <p className="text-caption text-muted">暂无证据绑定。</p>
        ) : (
          <EvidenceList
            links={detail.evidence_links}
            onToggleFavorite={onToggleFavorite}
            pendingSourceId={pendingSourceId}
          />
        )}
      </section>
    </div>
  );
}

function RelationDetailBody({
  detail,
  onSelectNode,
  onToggleFavorite,
  pendingSourceId,
}: {
  detail: RelationDetail;
  onSelectNode: (entityId: string) => void;
  onToggleFavorite: (source: SourceBrief, saved: boolean) => void;
  pendingSourceId: string | null;
}) {
  const relation = detail.relation;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold text-secondary">
          {relationTypeLabel(relation)}
        </span>
        {shouldShowAiInferred(
          relation.is_inferred,
          relation.proposed_by,
        ) ? (
          <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold text-[var(--status-inferred)]">
            AI 推断
          </span>
        ) : null}
        {relation.superseded_at ? (
          <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold text-muted">
            已替代
          </span>
        ) : null}
      </div>

      {relation.superseded_at ? (
        <p className="text-caption leading-relaxed text-muted">
          该关系已被更新的推断路径替代，仅保留审计记录；默认不参与图谱统计与上下文。
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 rounded-panel bg-subtle p-3.5 text-body">
        <button
          type="button"
          onClick={() => onSelectNode(detail.source_entity.id)}
          className="font-semibold text-brand hover:underline"
        >
          {detail.source_entity.name}
        </button>
        <span className="text-muted">→</span>
        <button
          type="button"
          onClick={() => onSelectNode(detail.target_entity.id)}
          className="font-semibold text-brand hover:underline"
        >
          {detail.target_entity.name}
        </button>
      </div>

      {relation.custom_definition ? (
        <p className="text-caption leading-relaxed text-secondary">
          {relation.custom_definition}
        </p>
      ) : null}

      <section className="space-y-2">
        <SectionTitle>证据与来源</SectionTitle>
        <ProvenanceBlock
          proposedBy={relation.proposed_by}
          isInferred={relation.is_inferred}
          rationale={relation.inference_rationale}
        />
        {detail.evidence_links.length === 0 ? (
          <p className="text-caption text-muted">暂无证据绑定。</p>
        ) : (
          <EvidenceList
            links={detail.evidence_links}
            onToggleFavorite={onToggleFavorite}
            pendingSourceId={pendingSourceId}
          />
        )}
      </section>
    </div>
  );
}

interface InspectorDrawerProps {
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  entityDetail: EntityDetail | undefined;
  relationDetail: RelationDetail | undefined;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onSelectNode: (entityId: string) => void;
  onSelectRelation: (relationId: string) => void;
}

export function InspectorDrawer({
  selectedNodeId,
  selectedEdgeId,
  entityDetail,
  relationDetail,
  loading,
  error,
  onClose,
  onSelectNode,
  onSelectRelation,
}: InspectorDrawerProps) {
  const { showToast } = useToast();
  const favoriteMutation = useToggleSourceFavorite();
  const entityMutation = useUpdateGraphEntity();
  const relationMutation = useUpdateGraphRelation();
  const [editing, setEditing] = useState<
    "entity" | "relation" | null
  >(null);
  const open = selectedNodeId !== null || selectedEdgeId !== null;
  const pendingSourceId = favoriteMutation.isPending
    ? (favoriteMutation.variables?.sourceId ?? null)
    : null;
  const aliases = entityDetail?.entity.aliases ?? [];
  const canEditEntity =
    entityDetail !== undefined && !entityDetail.entity.is_root;
  const canEditRelation =
    relationDetail !== undefined &&
    !relationDetail.relation.superseded_at;

  useEffect(() => {
    setEditing(null);
  }, [selectedNodeId, selectedEdgeId]);

  const toggleFavorite = (
    source: SourceBrief,
    saved: boolean,
  ) => {
    favoriteMutation.mutate(
      { sourceId: source.id, saved },
      {
        onSuccess: (result) => {
          showToast(
            result.saved_by_user
              ? "已收藏原文片段，将长期保留。"
              : result.retention_state === "EXCERPT_PURGED"
                ? "已取消收藏；原文片段已归档。"
                : "已取消收藏。",
            "success",
          );
        },
        onError: () => {
          showToast("收藏状态更新失败，请重试。", "error");
        },
      },
    );
  };

  const saveEntity = async (patch: GraphEntityPatchInput) => {
    if (!selectedNodeId) return;
    await entityMutation.mutateAsync({
      entityId: selectedNodeId,
      patch,
    });
    setEditing(null);
    showToast("节点属性已保存。", "success");
  };

  const saveRelation = async (patch: GraphRelationPatchInput) => {
    if (!selectedEdgeId) return;
    await relationMutation.mutateAsync({
      relationId: selectedEdgeId,
      patch,
    });
    setEditing(null);
    showToast("关系属性已保存，邻域关系复核已排队。", "success");
  };

  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose, open]);

  if (!open) return null;

  const title = selectedNodeId
    ? entityDetail?.entity.name || "实体详情"
    : relationDetail
      ? `${relationTypeLabel(relationDetail.relation)}（关系）`
      : "关系详情";

  return (
    <aside className="graph-drawer-enter absolute right-0 top-0 z-40 flex h-full w-[380px] max-w-[calc(100%-32px)] flex-col bg-surface">
      <div className="flex items-start justify-between gap-3 border-b border-[var(--bg-subtle)] p-4">
        <div className="min-w-0">
          <h2 className="truncate text-title font-bold text-primary">
            {title}
          </h2>
          {selectedNodeId && aliases.length > 0 ? (
            <p
              className="mt-0.5 truncate text-caption text-muted"
              title={aliases.join("、")}
            >
              别名：{aliases.join("、")}
            </p>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-3">
          {editing === null &&
          ((selectedNodeId !== null && canEditEntity) ||
            (selectedEdgeId !== null && canEditRelation)) ? (
            <button
              type="button"
              onClick={() =>
                setEditing(
                  selectedNodeId !== null ? "entity" : "relation",
                )
              }
              className="text-caption font-semibold text-brand hover:underline"
            >
              编辑
            </button>
          ) : null}
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭详情"
            className="shrink-0 text-muted transition-colors hover:text-primary"
          >
            ✕
          </button>
        </div>
      </div>
      <div className="flex-1 overflow-y-auto p-4">
        {loading ? (
          <p className="text-body text-secondary">正在加载详情…</p>
        ) : error ? (
          <p className="text-body text-danger">{error}</p>
        ) : editing === "entity" && entityDetail ? (
          <EntityEditForm
            entity={entityDetail.entity}
            onCancel={() => setEditing(null)}
            onSave={saveEntity}
          />
        ) : editing === "relation" && relationDetail ? (
          <RelationEditForm
            relation={relationDetail.relation}
            sourceName={relationDetail.source_entity.name}
            targetName={relationDetail.target_entity.name}
            onCancel={() => setEditing(null)}
            onSave={saveRelation}
          />
        ) : selectedNodeId && entityDetail ? (
          <EntityDetailBody
            detail={entityDetail}
            onSelectRelation={onSelectRelation}
            onToggleFavorite={toggleFavorite}
            pendingSourceId={pendingSourceId}
          />
        ) : selectedEdgeId && relationDetail ? (
          <RelationDetailBody
            detail={relationDetail}
            onSelectNode={onSelectNode}
            onToggleFavorite={toggleFavorite}
            pendingSourceId={pendingSourceId}
          />
        ) : (
          <p className="text-body text-muted">暂无可展示的详情。</p>
        )}
      </div>
    </aside>
  );
}
