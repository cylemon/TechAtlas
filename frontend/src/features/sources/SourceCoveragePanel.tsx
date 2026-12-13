import type { SeedDomain, SourceCategory } from "../../lib/types";
import {
  useDomainSourceRejections,
  useReevaluateDomainSourceRejection,
  useRestoreDomainSourceRejection,
} from "../domains/queries";
import { sourceCategoryLabel } from "./sourceCategory";

const STATUS_LABELS = {
  OK: "已覆盖",
  THIN: "偏薄",
  MISSING: "缺失",
} as const;

const STATUS_CLASSES = {
  OK: "text-verified",
  THIN: "text-review",
  MISSING: "text-danger",
} as const;

export function SourceCoveragePanel({
  domain,
  supplementing = false,
  onSupplement,
}: {
  domain: SeedDomain;
  supplementing?: boolean;
  onSupplement?: () => void;
}) {
  const coverage = domain.source_coverage;
  const required = coverage.required_categories ?? [];
  const rejectionsQuery = useDomainSourceRejections(
    domain.id,
    (coverage.rejected_count ?? 0) > 0,
  );
  const restore = useRestoreDomainSourceRejection(domain.id);
  const reevaluate = useReevaluateDomainSourceRejection(
    domain.id,
  );
  if (required.length === 0) return null;
  const gaps = coverage.gaps ?? [];
  const rejections = rejectionsQuery.data?.items ?? [];
  const sourceBusy =
    domain.source_job?.status === "PENDING" ||
    domain.source_job?.status === "RUNNING";
  const rejectionBusy = restore.isPending || reevaluate.isPending;
  const canSupplement =
    Boolean(onSupplement) &&
    gaps.length > 0 &&
    !sourceBusy &&
    !supplementing;

  return (
    <div className="atlas-flat-inset border border-[var(--border-default)] px-3 py-2.5 text-caption">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-secondary">信源覆盖</span>
        <span className="text-muted">
          核心源{" "}
          <span className="font-mono text-secondary">
            {coverage.core_count}/{coverage.core_target}
          </span>
        </span>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-3">
        {required.map((category: SourceCategory) => {
          const item = coverage.categories?.[category];
          const status = item?.status ?? "MISSING";
          return (
            <span key={category} className="flex items-center gap-1.5">
              <span className="text-muted">
                {sourceCategoryLabel(category)}
              </span>
              <span className={STATUS_CLASSES[status]}>
                {STATUS_LABELS[status]}
              </span>
              <span className="font-mono text-muted">
                {item?.active_count ?? 0}
              </span>
            </span>
          );
        })}
      </div>
      {gaps.length > 0 ? (
        <p className="mt-1.5 text-review">
          缺口：{gaps.map(sourceCategoryLabel).join("、")}
        </p>
      ) : null}
      {rejections.length > 0 ? (
        <div className="mt-1.5 space-y-1">
          <p className="text-muted">
            已拒绝 {rejections.length} 个信源建议
          </p>
          {rejections.slice(0, 4).map((item) => (
            <div
              key={item.rejection_id}
              className="flex flex-wrap items-center gap-2"
            >
              <span
                className="min-w-0 max-w-[14rem] truncate text-secondary"
                title={
                  item.source_name ||
                  item.endpoint_or_query ||
                  item.source_key
                }
              >
                {item.source_name ||
                  item.endpoint_or_query ||
                  item.source_key}
              </span>
              <span className="text-muted">
                {item.origin === "USER" ? "用户拒绝" : "自动拒绝"}
              </span>
              {!sourceBusy && !rejectionBusy ? (
                <button
                  type="button"
                  onClick={() =>
                    item.origin === "USER"
                      ? restore.mutate(item.rejection_id)
                      : reevaluate.mutate(item.rejection_id)
                  }
                  className="font-medium text-brand hover:underline"
                >
                  {item.origin === "USER" ? "恢复候选" : "重新评估"}
                </button>
              ) : null}
            </div>
          ))}
          {rejections.length > 4 ? (
            <p className="text-muted">
              其余 {rejections.length - 4} 条已省略。
            </p>
          ) : null}
        </div>
      ) : coverage.rejected_keys.length > 0 ? (
        <p
          className="mt-1.5 truncate text-muted"
          title={coverage.rejected_keys.join("、")}
        >
          已拒绝 {coverage.rejected_count} 个信源建议：
          {coverage.rejected_keys.slice(0, 3).join("、")}
          {coverage.rejected_keys.length > 3 ? "…" : ""}
        </p>
      ) : null}
      {canSupplement ? (
        <button
          type="button"
          onClick={onSupplement}
          className="mt-1.5 font-medium text-brand hover:underline"
        >
          补充缺失类别
        </button>
      ) : null}
      {sourceBusy ? (
        <p className="mt-1 text-muted">信源发现进行中，完成后自动刷新覆盖。</p>
      ) : null}
    </div>
  );
}
