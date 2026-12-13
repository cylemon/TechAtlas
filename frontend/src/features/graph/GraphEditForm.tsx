import { useState } from "react";

import type {
  GraphEdge,
  GraphEntityPatchInput,
  GraphNode,
  GraphRelationPatchInput,
} from "../../lib/types";
import {
  ENTITY_TYPE_LABELS,
  RELATION_TYPE_LABELS,
} from "./graphLabels";

const inputClass =
  "w-full rounded-control bg-subtle px-3 py-2 text-body text-primary placeholder:text-muted disabled:cursor-not-allowed disabled:text-muted";

function parseList(value: string): string[] {
  const seen = new Set<string>();
  const items: string[] = [];
  for (const raw of value.split(/[\n,，、;；]+/)) {
    const item = raw.trim();
    if (!item || seen.has(item.toLowerCase())) continue;
    seen.add(item.toLowerCase());
    items.push(item);
  }
  return items;
}

function listText(values: string[]): string {
  return values.join("\n");
}

function sameList(left: string[], right: string[]): boolean {
  return (
    left.length === right.length &&
    left.every((item, index) => item === right[index])
  );
}

function FormButtons({
  busy,
  dirty,
  onCancel,
  onSave,
}: {
  busy: boolean;
  dirty: boolean;
  onCancel: () => void;
  onSave: () => void;
}) {
  return (
    <div className="flex justify-end gap-2 border-t border-[var(--border-default)] pt-3">
      <button
        type="button"
        disabled={busy}
        onClick={onCancel}
        className="rounded-control bg-subtle px-3 py-1.5 text-caption font-semibold text-secondary transition-colors hover:bg-[var(--bg-canvas)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        取消
      </button>
      <button
        type="button"
        disabled={busy || !dirty}
        onClick={onSave}
        className="rounded-control bg-brand px-3 py-1.5 text-caption font-semibold text-[var(--text-on-solid)] transition-opacity disabled:cursor-not-allowed disabled:opacity-50"
      >
        {busy ? "保存中…" : "保存修改"}
      </button>
    </div>
  );
}

function ErrorLine({ message }: { message: string | null }) {
  if (!message) return null;
  return <p className="text-caption text-danger">{message}</p>;
}

export function EntityEditForm({
  entity,
  onCancel,
  onSave,
}: {
  entity: GraphNode;
  onCancel: () => void;
  onSave: (patch: GraphEntityPatchInput) => Promise<void>;
}) {
  const [name, setName] = useState(entity.name);
  const [entityType, setEntityType] = useState(entity.entity_type);
  const [aliases, setAliases] = useState(listText(entity.aliases));
  const [customLabel, setCustomLabel] = useState(
    entity.custom_label ?? "",
  );
  const [customDefinition, setCustomDefinition] = useState(
    entity.custom_definition ?? "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isCustom = entityType === "CUSTOM_ENTITY";
  const cleanedName = name.trim();
  const cleanedAliases = parseList(aliases);
  const cleanedCustomLabel = customLabel.trim();
  const cleanedCustomDefinition = customDefinition.trim();
  const dirty =
    cleanedName !== entity.name ||
    entityType !== entity.entity_type ||
    !sameList(cleanedAliases, entity.aliases) ||
    (isCustom &&
      (cleanedCustomLabel !== (entity.custom_label ?? "") ||
        cleanedCustomDefinition !==
          (entity.custom_definition ?? "")));
  const valid =
    Boolean(cleanedName) &&
    (!isCustom ||
      (Boolean(cleanedCustomLabel) &&
        Boolean(cleanedCustomDefinition)));

  const submit = async () => {
    if (busy || !dirty || !valid) return;
    setBusy(true);
    setError(null);
    try {
      await onSave({
        name: cleanedName,
        entity_type: entityType,
        aliases: cleanedAliases,
        ...(isCustom
          ? {
              custom_label: cleanedCustomLabel,
              custom_definition: cleanedCustomDefinition,
            }
          : {}),
        expected_updated_at: entity.updated_at,
      });
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "保存失败，请刷新详情后重试。",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="rounded-panel bg-subtle p-3.5 text-caption leading-relaxed text-muted">
        直接修改会标记为“用户直接编辑”，不会新增原文证据；证据边仍保留其来源记录。
      </div>

      <label className="block space-y-1">
        <span className="text-caption font-semibold text-secondary">
          节点名称
        </span>
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          className={inputClass}
          disabled={busy}
          maxLength={200}
        />
      </label>

      <label className="block space-y-1">
        <span className="text-caption font-semibold text-secondary">
          节点类型
        </span>
        <select
          value={entityType}
          onChange={(event) => setEntityType(event.target.value)}
          className={inputClass}
          disabled={busy}
        >
          {Object.entries(ENTITY_TYPE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>

      <label className="block space-y-1">
        <span className="text-caption font-semibold text-secondary">
          别名
        </span>
        <textarea
          value={aliases}
          onChange={(event) => setAliases(event.target.value)}
          rows={2}
          className={`${inputClass} resize-none`}
          placeholder="每行或逗号分隔一项"
          disabled={busy}
        />
      </label>

      {isCustom ? (
        <>
          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              自定义标签
            </span>
            <input
              value={customLabel}
              onChange={(event) =>
                setCustomLabel(event.target.value)
              }
              className={inputClass}
              disabled={busy}
              maxLength={100}
            />
          </label>
          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              自定义定义
            </span>
            <textarea
              value={customDefinition}
              onChange={(event) =>
                setCustomDefinition(event.target.value)
              }
              rows={2}
              className={`${inputClass} resize-none`}
              disabled={busy}
            />
          </label>
        </>
      ) : null}

      <ErrorLine message={error} />
      <FormButtons
        busy={busy}
        dirty={dirty && valid}
        onCancel={onCancel}
        onSave={() => void submit()}
      />
    </div>
  );
}

export function RelationEditForm({
  relation,
  sourceName,
  targetName,
  onCancel,
  onSave,
}: {
  relation: GraphEdge;
  sourceName: string;
  targetName: string;
  onCancel: () => void;
  onSave: (patch: GraphRelationPatchInput) => Promise<void>;
}) {
  const [relationType, setRelationType] = useState(
    relation.relation_type,
  );
  const [customLabel, setCustomLabel] = useState(
    relation.custom_label ?? "",
  );
  const [customDefinition, setCustomDefinition] = useState(
    relation.custom_definition ?? "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isCustom = relationType === "CUSTOM_RELATION";
  const cleanedCustomLabel = customLabel.trim();
  const cleanedCustomDefinition = customDefinition.trim();
  const dirty =
    relationType !== relation.relation_type ||
    (isCustom &&
      (cleanedCustomLabel !== (relation.custom_label ?? "") ||
        cleanedCustomDefinition !==
          (relation.custom_definition ?? "")));
  const valid =
    !isCustom ||
    (Boolean(cleanedCustomLabel) &&
      Boolean(cleanedCustomDefinition));

  const submit = async () => {
    if (busy || !dirty || !valid) return;
    setBusy(true);
    setError(null);
    try {
      await onSave({
        relation_type: relationType,
        ...(isCustom
          ? {
              custom_label: cleanedCustomLabel,
              custom_definition: cleanedCustomDefinition,
            }
          : {}),
        expected_updated_at: relation.updated_at,
      });
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "保存失败，请刷新详情后重试。",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="rounded-panel bg-subtle p-3.5 text-body">
        <span className="font-semibold text-primary">{sourceName}</span>
        <span className="mx-2 text-muted">→</span>
        <span className="font-semibold text-primary">{targetName}</span>
      </div>

      <label className="block space-y-1">
        <span className="text-caption font-semibold text-secondary">
          关系类型
        </span>
        <select
          value={relationType}
          onChange={(event) => setRelationType(event.target.value)}
          className={inputClass}
          disabled={busy}
        >
          {Object.entries(RELATION_TYPE_LABELS)
            .filter(([value]) => value !== "IN_DOMAIN")
            .map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          <option value="CUSTOM_RELATION">自定义关系</option>
        </select>
      </label>

      {isCustom ? (
        <>
          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              自定义标签
            </span>
            <input
              value={customLabel}
              onChange={(event) =>
                setCustomLabel(event.target.value)
              }
              className={inputClass}
              disabled={busy}
              maxLength={100}
            />
          </label>
          <label className="block space-y-1">
            <span className="text-caption font-semibold text-secondary">
              自定义定义
            </span>
            <textarea
              value={customDefinition}
              onChange={(event) =>
                setCustomDefinition(event.target.value)
              }
              rows={2}
              className={`${inputClass} resize-none`}
              disabled={busy}
            />
          </label>
        </>
      ) : null}

      <p className="text-caption leading-relaxed text-muted">
        关系端点不可在这里更换；如方向或端点错误，请删除后新建。保存后会标记为用户直接编辑，并复核两端邻域的 AI 推断边。
      </p>
      <ErrorLine message={error} />
      <FormButtons
        busy={busy}
        dirty={dirty && valid}
        onCancel={onCancel}
        onSave={() => void submit()}
      />
    </div>
  );
}
