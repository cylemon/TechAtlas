import type {
  DataSource,
  DataSourceAdapterType,
  DataSourceScheduleReason,
} from "../../lib/types";

export const ADAPTER_LABELS: Record<DataSourceAdapterType, string> = {
  ARXIV: "arXiv 论文流",
  SEMANTIC_SCHOLAR: "Semantic Scholar 检索",
  RSS_ATOM: "RSS / Atom 订阅",
  GITHUB_TOPIC: "GitHub 仓库 / Topic",
  WEB_MONITOR: "网页监控",
};

export const FREQUENCY_PRESETS = [3600, 21600, 43200, 86400];

export function adapterLabel(type: DataSourceAdapterType): string {
  return ADAPTER_LABELS[type] ?? type;
}

export function formatFetchInterval(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 60) return "—";
  if (seconds % 3600 === 0) return `每 ${seconds / 3600} 小时`;
  if (seconds % 60 === 0) return `每 ${seconds / 60} 分钟`;
  return `每 ${seconds} 秒`;
}

export function formatSourceTime(value: string | null): string {
  if (!value) return "从未";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (part: number) => String(part).padStart(2, "0");
  return [
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
    `${pad(date.getHours())}:${pad(date.getMinutes())}`,
  ].join(" ");
}

export function isLastFetchStale(source: DataSource): boolean {
  return source.last_fetched_at !== null && source.last_attempt_at === null;
}

export function scheduleReasonLabel(
  reason: DataSourceScheduleReason,
): string {
  switch (reason) {
    case "PAUSED":
      return "已暂停（不参与定时采集）";
    case "NO_ACTIVE_DOMAIN":
      return "无激活领域订阅（不参与定时采集）";
    case "POOL_ONLY":
      return "仅参与兜底池抓取";
    case "SCHEDULED":
      return "已加入定时采集";
  }
}

export function jobStatusLabel(status: string): string {
  switch (status) {
    case "PENDING":
      return "排队中";
    case "RUNNING":
      return "抓取中";
    case "COMPLETED":
      return "已完成";
    case "FAILED":
      return "失败";
    case "CANCELLED":
      return "已取消";
    default:
      return status;
  }
}
