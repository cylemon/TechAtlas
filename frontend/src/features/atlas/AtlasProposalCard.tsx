import type {
  AtlasMessage,
  ProposalReceipt,
  SystemEventMetadata,
} from "../../lib/types";
import { ATLAS_MESSAGE_KIND_LABELS } from "./atlasLabels";

export type CandidateCenterTarget = "domain" | "knowledge";

function webVerificationLabel(
  receipt: ProposalReceipt,
): string {
  const web = receipt.web_verification;
  const status = web?.status ?? "";
  const references = web?.reference_count ?? 0;
  const evidence = web?.evidence_count ?? 0;
  if (status === "EVIDENCE_FOUND") {
    return `已联网核验：${references} 条参考，${evidence} 条原文证据`;
  }
  if (status === "REFERENCES_ONLY") {
    return `已联网核验：${references} 条参考，未找到逐字证据`;
  }
  if (status === "NO_RESULTS") {
    return "联网核验无结果，已按无外部证据处理";
  }
  if (status === "FAILED") {
    return "联网核验失败，已跳过";
  }
  if (status === "SKIPPED_DISABLED") {
    return "联网核验未启用";
  }
  if (status === "SKIPPED_UNCONFIGURED") {
    return "未配置联网核验";
  }
  return receipt.status === "JUDGING"
    ? "判断进行中"
    : "未执行联网核验";
}

function receiptTarget(
  receipt: ProposalReceipt,
): CandidateCenterTarget | null {
  if (receipt.candidate_id) return "domain";
  if (receipt.item_ids?.length) return "knowledge";
  return null;
}

function eventTarget(
  eventType: string,
  payload: Record<string, unknown>,
): CandidateCenterTarget | null {
  if (eventType.startsWith("KNOWLEDGE_")) return "knowledge";
  if (eventType.startsWith("PROPOSAL_JUDGMENT")) {
    if (typeof payload.candidate_id === "string") return "domain";
    if (
      Array.isArray(payload.item_ids) &&
      payload.item_ids.length > 0
    ) {
      return "knowledge";
    }
  }
  return null;
}

export function ProposalReceiptCard({
  receipt,
  onOpenCandidates,
}: {
  receipt: ProposalReceipt;
  onOpenCandidates: (target: CandidateCenterTarget) => void;
}) {
  const target = receiptTarget(receipt);
  const trustLabel =
    receipt.trust === "FACT"
      ? "有原文证据"
      : receipt.trust === "INFERRED"
        ? "AI 推断"
        : null;
  return (
    <div
      data-no-drag
      className="rounded-panel border border-[var(--bg-subtle)] bg-[var(--bg-canvas)] px-3.5 py-3 text-body"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-caption font-semibold text-secondary">
            提案回执
          </span>
          {trustLabel ? (
            <span
              className={`rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold ${
                receipt.trust === "FACT"
                  ? "text-verified"
                  : "text-[var(--status-inferred)]"
              }`}
            >
              {trustLabel}
            </span>
          ) : null}
          {receipt.integration_status === "INTEGRATING" ? (
            <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold text-brand">
              正在生成整合方案
            </span>
          ) : null}
          {receipt.status === "JUDGING" ? (
            <span className="rounded-chip bg-subtle px-2 py-0.5 text-caption font-semibold text-review">
              后台判断中
            </span>
          ) : null}
        </div>
        {target ? (
          <button
            type="button"
            onClick={() => onOpenCandidates(target)}
            className="rounded-control bg-brand px-2.5 py-1 text-caption font-semibold text-[var(--text-on-solid)] transition-opacity hover:opacity-90"
          >
            {target === "domain" ? "查看候选领域" : "查看候选知识"}
          </button>
        ) : null}
      </div>
      <p className="mt-1.5 text-caption leading-relaxed text-secondary">
        {receipt.message ||
          (receipt.status === "JUDGING"
            ? "判断超时，已在后台继续；完成后可在候选中心查看。"
            : "提案已提交。")}
      </p>
      <p className="mt-1 text-caption text-muted">
        {webVerificationLabel(receipt)}
      </p>
      {receipt.reasons?.length ? (
        <p className="mt-1 line-clamp-2 text-caption text-muted">
          {receipt.reasons[0]}
        </p>
      ) : null}
    </div>
  );
}

export function SystemEventRow({
  message,
  onOpenCandidates,
}: {
  message: AtlasMessage;
  onOpenCandidates: (target: CandidateCenterTarget) => void;
}) {
  const metadata = (message.metadata ?? {}) as SystemEventMetadata;
  const eventType = String(metadata.event_type ?? "");
  const payload = metadata.payload ?? {};
  const target = eventTarget(eventType, payload);
  return (
    <div className="flex items-start gap-2.5 py-1 text-caption text-secondary">
      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-pill bg-[var(--text-muted)]" />
      <div className="min-w-0 flex-1">
        <p className="text-caption font-semibold text-muted">
          {ATLAS_MESSAGE_KIND_LABELS.SYSTEM_EVENT}
        </p>
        <p className="leading-relaxed">{message.content}</p>
        {target ? (
          <button
            type="button"
            onClick={() => onOpenCandidates(target)}
            className="mt-0.5 font-medium text-brand hover:underline"
          >
            {target === "domain" ? "查看候选领域" : "查看候选知识"}
          </button>
        ) : null}
      </div>
    </div>
  );
}
