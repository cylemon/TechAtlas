import { useState } from "react";

import { DataSourcesTab } from "../sources/DataSourcesTab";
import { GovernanceTab } from "./GovernanceTab";
import { ModelsKeysTab } from "./ModelsKeysTab";
import { SearchToolsTab } from "./SearchToolsTab";

type SettingsTab = "gov" | "sources" | "search" | "models";

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: "gov", label: "治理参数配置" },
  { id: "sources", label: "数据信源通道" },
  { id: "search", label: "检索与核验" },
  { id: "models", label: "模型与密钥" },
];

export function SettingsPage() {
  const [tab, setTab] = useState<SettingsTab>("gov");

  return (
    <div className="flex h-full flex-col bg-canvas">
      <div className="mx-auto flex w-full max-w-[1440px] items-center justify-between gap-4 px-6 py-3.5">
        <div className="flex items-center gap-6 overflow-x-auto">
          {TABS.map((item) => {
            const active = item.id === tab;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`shrink-0 border-b-2 py-2 text-body transition-colors ${
                  active
                    ? "border-[var(--color-brand)] font-bold text-brand"
                    : "border-transparent font-medium text-secondary hover:text-primary"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
        <span className="hidden shrink-0 font-mono text-caption text-muted sm:block">
          所有设置仅保存在本机
        </span>
      </div>

      <div className="mx-auto w-full max-w-[1440px] flex-1 overflow-y-auto px-6 pb-10">
        {tab === "gov" && <GovernanceTab />}
        {tab === "sources" && <DataSourcesTab />}
        {tab === "search" && <SearchToolsTab />}
        {tab === "models" && <ModelsKeysTab />}
      </div>
    </div>
  );
}
