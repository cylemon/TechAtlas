import type { DomainCandidate } from "../../lib/types";

export const ADMISSION_LABELS: Record<string, string> = {
  DOMAIN: "可创建领域",
  KNOWLEDGE_POINT: "更像知识点",
  EXISTING_DOMAIN: "已有相关领域",
  DUPLICATE: "重复领域",
  INSUFFICIENT: "信息不足",
};

export const ADMISSION_BLOCKING_PREFIX = "准入结论不是 DOMAIN";

export function admissionDecisionLabel(
  decision: string | undefined,
): string | null {
  return decision && decision !== "DOMAIN"
    ? ADMISSION_LABELS[decision] ?? decision
    : null;
}

export function isAdmissionRejected(
  candidate: DomainCandidate,
): boolean {
  const decision = candidate.admission.decision;
  return Boolean(decision && decision !== "DOMAIN");
}

export function admissionReasons(
  candidate: DomainCandidate,
): string[] {
  const reasons = (candidate.admission.reasons ?? [])
    .map((reason) => reason.trim())
    .filter(Boolean);
  if (reasons.length > 0) return reasons;
  const fallback = candidate.curator_rationale?.trim();
  return fallback
    ? [fallback]
    : ["领域判断认为该概念未达到领域准入标准。"];
}

export function admissionReasonSummary(
  candidate: DomainCandidate,
): string | null {
  if (!isAdmissionRejected(candidate)) return null;
  return admissionReasons(candidate)[0] ?? null;
}
