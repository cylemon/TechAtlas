import { useEffect, useState, type ReactNode } from "react";

import { useToast } from "../../components/Toast";
import type { SourceConfig } from "../../lib/types";
import {
  useGovernanceConfig,
  useUpdateGovernanceConfig,
} from "./queries";

const DEFAULT_MAX_CANDIDATES = 3;
const MIN_MAX_CANDIDATES = 1;
const MAX_MAX_CANDIDATES = 10;

const DEFAULT_SOURCE: SourceConfig = {
  zero_relevance_unbind_threshold: 20,
  no_relevant_days: 90,
  max_sources_per_domain: 15,
  max_sources_per_category: 3,
  cold_start_days: 45,
  news_scan_include_patch: false,
  max_new_sources_per_day: 10,
  max_audits_per_day: 12,
  audit_interval_hours: 24,
  discovery_search_api_enabled: false,
};

const inputClass =
  "w-full rounded-control border border-[var(--border-default)] bg-canvas px-3 py-2 font-mono text-body text-primary transition-colors focus:border-[var(--color-brand)] disabled:cursor-not-allowed disabled:text-muted";

function parseMaxCandidates(raw: string): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  if (
    !Number.isInteger(value) ||
    value < MIN_MAX_CANDIDATES ||
    value > MAX_MAX_CANDIDATES
  ) {
    return null;
  }
  return value;
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <span className="block text-caption font-semibold text-primary">
        {label}
      </span>
      {children}
      <p className="text-caption leading-relaxed text-muted">{hint}</p>
    </div>
  );
}

export function GovernanceTab() {
  const configQuery = useGovernanceConfig();
  const updateConfig = useUpdateGovernanceConfig();
  const { showToast } = useToast();
  const [draft, setDraft] = useState("");
  const [sourceDraft, setSourceDraft] =
    useState<SourceConfig>(DEFAULT_SOURCE);

  const savedValue =
    configQuery.data?.scout.max_candidates_per_item;
  const savedSource = configQuery.data?.source;

  useEffect(() => {
    if (savedValue !== undefined) {
      setDraft(String(savedValue));
    }
  }, [savedValue]);

  useEffect(() => {
    if (savedSource) {
      setSourceDraft(savedSource);
    }
  }, [savedSource]);

  if (configQuery.isLoading) {
    return (
      <p className="py-8 text-body text-secondary">正在加载治理参数…</p>
    );
  }

  if (configQuery.isError || savedValue === undefined) {
    return (
      <div className="space-y-2 py-8">
        <p className="text-body text-danger">
          {configQuery.error instanceof Error
            ? configQuery.error.message
            : "加载治理参数失败。"}
        </p>
        <button
          type="button"
          onClick={() => void configQuery.refetch()}
          className="text-body font-medium text-brand hover:underline"
        >
          重试
        </button>
      </div>
    );
  }

  const updateSource = (
    key: keyof SourceConfig,
    value: number | boolean,
  ) => {
    setSourceDraft((current) => ({ ...current, [key]: value }));
  };

  const handleSave = async () => {
    const value = parseMaxCandidates(draft);
    if (value === null) {
      showToast("单条内容候选上限需为 1–10 的整数。", "error");
      return;
    }
    if (
      sourceDraft.zero_relevance_unbind_threshold < 1 ||
      sourceDraft.zero_relevance_unbind_threshold > 200 ||
      sourceDraft.no_relevant_days < 1 ||
      sourceDraft.no_relevant_days > 730 ||
      sourceDraft.max_sources_per_domain < 1 ||
      sourceDraft.max_sources_per_domain > 30 ||
      sourceDraft.max_sources_per_category < 1 ||
      sourceDraft.max_sources_per_category > 10 ||
      sourceDraft.cold_start_days < 0 ||
      sourceDraft.cold_start_days > 365 ||
      sourceDraft.max_new_sources_per_day < 0 ||
      sourceDraft.max_new_sources_per_day > 100 ||
      sourceDraft.max_audits_per_day < 0 ||
      sourceDraft.max_audits_per_day > 200 ||
      sourceDraft.audit_interval_hours < 1 ||
      sourceDraft.audit_interval_hours > 168
    ) {
      showToast("信源治理参数超出允许范围。", "error");
      return;
    }
    try {
      await updateConfig.mutateAsync({
        scout: { max_candidates_per_item: value },
        source: sourceDraft,
      });
      showToast("治理参数已保存。", "success");
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "保存治理参数失败。",
        "error",
      );
    }
  };

  const handleRestoreDefaults = () => {
    setDraft(String(DEFAULT_MAX_CANDIDATES));
    setSourceDraft(DEFAULT_SOURCE);
    showToast("已恢复默认值，点击保存后生效。", "info");
  };

  return (
    <div className="atlas-square-cards space-y-6 text-body">
      <section className="grid grid-cols-1 gap-4 border-b border-[var(--border-default)]/70 pb-6 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4">
          <h3 className="text-body font-bold text-primary">候选抽取策略</h3>
          <p className="mt-1 text-caption leading-relaxed text-muted">
            控制领域侦察 在单条抓取内容中向候选领域写入的新领域数量上限，避免过度发散。
          </p>
        </div>
        <div className="atlas-card p-5 lg:col-span-8">
          <div className="max-w-md space-y-1.5">
            <label
              htmlFor="govScoutMaxCandidates"
              className="block text-caption font-semibold text-primary"
            >
              单条内容候选上限
            </label>
            <input
              id="govScoutMaxCandidates"
              data-testid="gov-max-candidates"
              type="number"
              min={MIN_MAX_CANDIDATES}
              max={MAX_MAX_CANDIDATES}
              step={1}
              value={draft}
              disabled={updateConfig.isPending}
              onChange={(event) => setDraft(event.target.value)}
              className={inputClass}
            />
            <p className="text-caption leading-relaxed text-muted">
              每条抓取内容最多写入的候选领域数，范围 1–10，默认 3。
            </p>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-4 border-b border-[var(--border-default)]/70 pb-6 lg:grid-cols-12 lg:gap-8">
        <div className="lg:col-span-4">
          <h3 className="text-body font-bold text-primary">信源管理自动化</h3>
          <p className="mt-1 text-caption leading-relaxed text-muted">
            配置信源管理自动审计、低效信源解绑及每日新建上限等风控阈值。
          </p>
        </div>
        <div className="atlas-card space-y-5 p-5 lg:col-span-8">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field
              label="低效解绑阈值"
              hint="信源管理绑定的信源连续零相关达到该次数后，才考虑在有用替代时解绑。"
            >
              <input
                type="number"
                min={1}
                max={200}
                step={1}
                value={sourceDraft.zero_relevance_unbind_threshold}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "zero_relevance_unbind_threshold",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="无相关命中天数"
              hint="长期没有相关产出的信源才进入低效评估；仍需足够处理样本。"
            >
              <input
                type="number"
                min={1}
                max={730}
                step={1}
                value={sourceDraft.no_relevant_days}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "no_relevant_days",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="每领域核心信源上限"
              hint="核心信源数量上限；超出的长尾内容由兜底池按需路由。"
            >
              <input
                type="number"
                min={1}
                max={30}
                step={1}
                value={sourceDraft.max_sources_per_domain}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "max_sources_per_domain",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="每类别核心信源上限"
              hint="官方、学术、代码、媒体、社区等每个类别最多保留的核心信源数。"
            >
              <input
                type="number"
                min={1}
                max={10}
                step={1}
                value={sourceDraft.max_sources_per_category}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "max_sources_per_category",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="冷启动保护天数"
              hint="新绑定信源在该天数内不因低产出被自动解绑；0 表示关闭保护。"
            >
              <input
                type="number"
                min={0}
                max={365}
                step={1}
                value={sourceDraft.cold_start_days}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "cold_start_days",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="每日新建信源上限"
              hint="信源管理每天最多创建的新信源数；复用现有信源不计入。"
            >
              <input
                type="number"
                min={0}
                max={100}
                step={1}
                value={sourceDraft.max_new_sources_per_day}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "max_new_sources_per_day",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="每日自动审计上限"
              hint="每天最多自动创建的信源审计任务数；0 表示关闭周期审计，不再自动创建信源审计任务。"
            >
              <input
                type="number"
                min={0}
                max={200}
                step={1}
                value={sourceDraft.max_audits_per_day}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "max_audits_per_day",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
            <Field
              label="信源审计周期（小时）"
              hint="周期性检查领域覆盖度与信源健康。"
            >
              <input
                type="number"
                min={1}
                max={168}
                step={1}
                value={sourceDraft.audit_interval_hours}
                disabled={updateConfig.isPending}
                onChange={(event) =>
                  updateSource(
                    "audit_interval_hours",
                    Number(event.target.value),
                  )
                }
                className={inputClass}
              />
            </Field>
          </div>
          <label className="flex cursor-pointer items-start gap-3 rounded-control border border-[var(--border-default)] bg-[var(--bg-canvas)]/70 p-3.5 transition-colors hover:border-[var(--color-brand)]/40">
            <input
              type="checkbox"
              checked={sourceDraft.news_scan_include_patch}
              disabled={updateConfig.isPending}
              onChange={(event) =>
                updateSource(
                  "news_scan_include_patch",
                  event.target.checked,
                )
              }
              className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--color-brand)]"
            />
            <span>
              <span className="block text-body font-semibold text-primary">
                简报包含纯 PATCH 版本发布
              </span>
              <span className="mt-0.5 block text-caption leading-relaxed text-muted">
                默认关闭。关闭后“最新扫描资讯”会过滤只有补丁版本号更新的
                GitHub Release，但条目流仍保留完整记录。
              </span>
            </span>
          </label>
          <label className="flex cursor-pointer items-start gap-3 rounded-control border border-[var(--border-default)] bg-[var(--bg-canvas)]/70 p-3.5 transition-colors hover:border-[var(--color-brand)]/40">
            <input
              type="checkbox"
              checked={sourceDraft.discovery_search_api_enabled}
              disabled={updateConfig.isPending}
              onChange={(event) =>
                updateSource(
                  "discovery_search_api_enabled",
                  event.target.checked,
                )
              }
              className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--color-brand)]"
            />
            <span>
              <span className="block text-body font-semibold text-primary">
                允许检索 API 参与信源发现
              </span>
              <span className="mt-0.5 block text-caption leading-relaxed text-muted">
                默认关闭。开启后会向已配置的检索服务发送领域名称，仅用于发现
                RSS/Atom 候选，仍需探测与相关性评分。
              </span>
            </span>
          </label>
        </div>
      </section>

      <div className="flex flex-wrap items-center justify-end gap-2.5">
        <button
          type="button"
          onClick={handleRestoreDefaults}
          disabled={updateConfig.isPending}
          className="rounded-control border border-[var(--border-default)] bg-surface px-4 py-2 text-body font-medium text-secondary transition-colors hover:bg-subtle hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
        >
          恢复默认
        </button>
        <button
          type="button"
          onClick={() => void handleSave()}
          disabled={updateConfig.isPending}
          className="rounded-control bg-brand px-5 py-2 text-body font-semibold text-[var(--text-on-solid)] shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50"
        >
          {updateConfig.isPending ? "保存中…" : "保存配置"}
        </button>
      </div>
    </div>
  );
}
