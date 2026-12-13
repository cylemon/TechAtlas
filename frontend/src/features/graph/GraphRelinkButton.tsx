import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useToast } from "../../components/Toast";
import {
  useGraphRelinkJob,
  useRelinkGraph,
} from "./queries";

const ACTIVE_STATUSES = new Set(["PENDING", "RUNNING"]);

export function GraphRelinkButton({
  domainId,
  className = "",
}: {
  domainId: string | null;
  className?: string;
}) {
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const relink = useRelinkGraph();
  const [jobId, setJobId] = useState<string | null>(null);
  const handledJobRef = useRef<string | null>(null);
  const jobQuery = useGraphRelinkJob(jobId);
  const job = jobQuery.data;
  const jobActive = Boolean(
    jobId &&
      (job === undefined ||
        (job !== null && ACTIVE_STATUSES.has(job.status))),
  );
  const active = relink.isPending || jobActive;
  const blocked = domainId === null;

  useEffect(() => {
    if (!job) return;
    if (handledJobRef.current === job.job_id) return;
    if (job.status === "COMPLETED") {
      handledJobRef.current = job.job_id;
      showToast(
        job.progress?.message || "关系已重新计算。",
        "success",
      );
      // 重算完成后立即重取画布与领域数据，无需手动刷新页面。
      void queryClient.invalidateQueries({ queryKey: ["graph"] });
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
      setJobId(null);
      return;
    }
    if (job.status === "FAILED" || job.status === "CANCELLED") {
      handledJobRef.current = job.job_id;
      showToast(
        job.error_message ||
          job.progress?.message ||
          "关系重算失败，请稍后重试。",
        "error",
      );
      setJobId(null);
    }
  }, [job, queryClient, showToast]);

  useEffect(() => {
    if (!jobQuery.isError || jobId === null) return;
    showToast("无法获取关系重算进度，请稍后重试。", "error");
    setJobId(null);
  }, [jobId, jobQuery.isError, showToast]);

  const start = () => {
    if (active || blocked || !domainId) return;
    relink.mutate(
      { domainId },
      {
        onSuccess: (payload) => {
          handledJobRef.current = null;
          if (!payload.job_id) {
            showToast("没有可复核的关系。", "info");
            return;
          }
          setJobId(payload.job_id);
          showToast(
            payload.queued
              ? "已开始重新计算关系。"
              : "已有关系重算任务在运行，正在跟随进度。",
            "info",
          );
        },
        onError: (error) => {
          showToast(
            error instanceof Error
              ? error.message
              : "无法启动关系重算，请稍后重试。",
            "error",
          );
        },
      },
    );
  };

  const tone =
    active || blocked
      ? "cursor-not-allowed text-muted"
      : "text-secondary hover:bg-subtle hover:text-primary";

  return (
    <button
      type="button"
      onClick={start}
      disabled={active || blocked}
      title="重新检查领域内的关系，尝试用更准确的两跳路径替代直接关系。"
      className={`inline-flex h-10 items-center gap-2 rounded-pill bg-surface px-3 text-body font-medium transition-colors ${tone} ${className}`.trim()}
    >
      <span
        aria-hidden="true"
        className="h-2 w-2 shrink-0 rounded-pill bg-[var(--status-inferred)]"
      />
      <span>{active ? "重算中…" : "重算关系"}</span>
    </button>
  );
}
