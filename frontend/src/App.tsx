import { useEffect, useState } from "react";

import { BrandLogo } from "./components/BrandLogo";
import { useToast } from "./components/Toast";
import {
  AtlasPanel,
  type AtlasContextDomain,
} from "./features/atlas/AtlasPanel";
import { BriefingPage } from "./features/briefings/BriefingPage";
import { DomainEvolutionPage } from "./features/domains/DomainEvolutionPage";
import { GraphPage } from "./features/graph/GraphPage";
import { ObservabilityPage } from "./features/ops/ObservabilityPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import {
  DEFAULT_THEME,
  THEME_STORAGE_KEY,
  isThemeId,
  nextThemeId,
  themeName,
  type ThemeId,
} from "./lib/themes";

type View = "briefing" | "graph" | "domain" | "ops" | "settings";

const VIEW_STORAGE_KEY = "techatlas.view";
const SIDEBAR_STORAGE_KEY = "techatlas.sidebar";
const DEFAULT_VIEW: View = "graph";

function readStoredSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "collapsed";
  } catch {
    return false;
  }
}

function readStoredView(): View {
  try {
    const stored = window.localStorage.getItem(VIEW_STORAGE_KEY);
    if (
      stored === "briefing" ||
      stored === "graph" ||
      stored === "domain" ||
      stored === "ops" ||
      stored === "settings"
    ) {
      return stored;
    }
  } catch {
    // Ignore storage failures and fall back to the default view.
  }
  return DEFAULT_VIEW;
}

function readStoredTheme(): ThemeId {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (isThemeId(stored)) {
      return stored;
    }
  } catch {
    // Ignore storage failures and fall back to the default theme.
  }
  return DEFAULT_THEME;
}

const NAV_ITEMS: Array<{
  id: View;
  label: string;
  icon: string;
  activeIconClass: string;
}> = [
  {
    id: "briefing",
    label: "科技风向",
    icon: "briefing",
    activeIconClass: "text-[var(--sidebar-accent)]",
  },
  {
    id: "graph",
    label: "知识图谱",
    icon: "graph",
    activeIconClass: "text-[var(--sidebar-accent)]",
  },
  {
    id: "domain",
    label: "领域演化",
    icon: "domain",
    activeIconClass: "text-[var(--sidebar-accent)]",
  },
  {
    id: "ops",
    label: "运行观测",
    icon: "ops",
    activeIconClass: "text-[var(--sidebar-accent)]",
  },
];

function NavIcon({
  name,
  className = "",
}: {
  name: string;
  className?: string;
}) {
  const common = {
    className: `h-[22px] w-[22px] shrink-0 ${className}`.trim(),
    fill: "none",
    stroke: "currentColor",
    viewBox: "0 0 24 24",
    strokeWidth: 1.5,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };

  switch (name) {
    case "graph":
      return (
        <svg {...common}>
          <path d="M11.3 9.9L9.9 5.8M13.6 10.5L17.5 7.1M14.0 12.9L17.0 14.2M11.9 14.2L11.6 18.2M9.9 12.7L6.5 13.8M10.2 10.7L6.6 8.0M5.4 8.5L5.3 12.9M6.2 15.1L10.5 18.6M18.5 7.5L18.2 13.5M17.1 15.6L12.6 18.7" />
          <circle cx="9.5" cy="4.5" r="1.35" />
          <circle cx="18.5" cy="6.2" r="1.35" />
          <circle cx="18.2" cy="14.8" r="1.35" />
          <circle cx="11.5" cy="19.5" r="1.35" />
          <circle cx="5.2" cy="14.2" r="1.35" />
          <circle cx="5.5" cy="7.2" r="1.35" />
          <circle cx="12" cy="12" r="2.2" />
        </svg>
      );
    case "domain":
      return (
        <svg {...common}>
          <circle cx="5.2" cy="6.2" r="1.65" />
          <circle cx="5.2" cy="17.8" r="1.65" />
          <circle cx="18.8" cy="6.2" r="1.65" />
          <path d="M6.85 6.2C11.5 6.2 12.5 17.8 19.4 17.8" />
          <path d="M6.85 17.8C11.5 17.8 12.5 6.2 17.15 6.2" />
          <path d="M17.4 15.4L19.8 17.8L17.4 20.2" />
        </svg>
      );
    case "briefing":
      return (
        <svg {...common}>
          <circle cx="11" cy="13" r="6.8" />
          <path d="M11 5.1V7.2M11 18.8V20.9M3.1 13H5.2M16.8 13H18.9" />
          <path d="M14.3 9.7L12.1 14.1L7.7 16.3L9.9 11.9Z" />
          <path d="M10.1 12.1L11.9 13.9" />
          <path d="M14.1 4.4A9.2 9.2 0 0 1 19.6 9.9" />
          <path d="M15.0 1.9A11.8 11.8 0 0 1 22.1 9.0" />
        </svg>
      );
    case "ops":
      return (
        <svg {...common}>
          <rect x="2.8" y="4.2" width="18.4" height="12.6" rx="1.8" />
          <path d="M5.6 10.8H8.4L10.3 7.6L13.1 13.8L14.8 10.8H18.4" />
          <path d="M12 16.8v3.4M8.5 20.2h7" />
        </svg>
      );
    case "settings":
      return (
        <svg {...common}>
          <path d="M10.19 5.04L10.79 2.58L13.21 2.58L13.81 5.04L15.50 5.74L17.66 4.42L19.38 6.14L18.06 8.30L18.76 9.99L21.22 10.59L21.22 13.01L18.76 13.61L18.06 15.30L19.38 17.46L17.66 19.18L15.50 17.86L13.81 18.56L13.21 21.02L10.79 21.02L10.19 18.56L8.50 17.86L6.34 19.18L4.62 17.46L5.94 15.30L5.24 13.61L2.78 13.01L2.78 10.59L5.24 9.99L5.94 8.30L4.62 6.14L6.34 4.42L8.50 5.74Z" />
          <circle cx="12" cy="11.8" r="4.4" />
          <circle cx="12" cy="11.8" r="2.1" />
        </svg>
      );
    case "theme":
      return (
        <svg {...common}>
          <path d="M12 2.8A9.2 9.2 0 1 0 12 21.2C13.1 21.2 13.9 20.3 13.9 19.3C13.9 18.8 13.7 18.4 13.4 18.0C13.1 17.7 12.9 17.2 12.9 16.7C12.9 15.6 13.8 14.7 14.9 14.7H17.1C19.8 14.7 21.2 12.6 21.2 10.2C21.2 6.0 17.0 2.8 12 2.8Z" />
          <circle cx="10.2" cy="7.0" r="1.15" fill="currentColor" stroke="none" />
          <circle cx="15.1" cy="7.7" r="1.15" fill="currentColor" stroke="none" />
          <circle cx="7.4" cy="11.3" r="1.15" fill="currentColor" stroke="none" />
          <circle cx="9.2" cy="16.0" r="1.4" />
        </svg>
      );
    default:
      return null;
  }
}

export function App() {
  const { showToast } = useToast();
  const [view, setView] = useState<View>(readStoredView);
  const [graphDomain, setGraphDomain] =
    useState<AtlasContextDomain | null>(null);
  const [domainPageDomain, setDomainPageDomain] =
    useState<AtlasContextDomain | null>(null);
  const [domainTabRequest, setDomainTabRequest] = useState<{
    tab: "knowledge" | "pool";
    nonce: number;
  } | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    readStoredSidebarCollapsed,
  );
  const [theme, setTheme] = useState<ThemeId>(readStoredTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Persisting the theme is best effort.
    }
  }, [theme]);

  useEffect(() => {
    try {
      window.localStorage.setItem(
        SIDEBAR_STORAGE_KEY,
        sidebarCollapsed ? "collapsed" : "expanded",
      );
    } catch {
      // Persisting the sidebar state is best effort.
    }
  }, [sidebarCollapsed]);

  // Keep the current page across refreshes instead of resetting to the home
  // graph view every time.
  useEffect(() => {
    try {
      window.localStorage.setItem(VIEW_STORAGE_KEY, view);
    } catch {
      // Persisting the current view is best effort.
    }
  }, [view]);

  const navButtonClass = (active: boolean) =>
    `flex w-full items-center py-2.5 text-title transition-colors ${
      sidebarCollapsed ? "justify-center px-0" : "gap-3 px-3"
    } ${
      active
        ? "bg-[var(--sidebar-bg-active)] font-semibold text-[var(--sidebar-text-active)] shadow-[inset_3px_0_0_var(--sidebar-accent)]"
        : "text-[var(--sidebar-text-secondary)] hover:bg-[var(--sidebar-bg-hover)] hover:text-[var(--sidebar-text)]"
    }`;

  const cycleTheme = () => {
    const next = nextThemeId(theme);
    setTheme(next);
    showToast(`已切换至：${themeName(next)}`, "info");
  };

  const openCandidateCenter = (target: "domain" | "knowledge") => {
    setDomainTabRequest({
      tab: target === "knowledge" ? "knowledge" : "pool",
      nonce: Date.now(),
    });
    setView("domain");
  };

  return (
    <div className="flex h-full">
      <aside
        className={`relative flex shrink-0 flex-col border-r border-[var(--sidebar-border)] bg-[var(--sidebar-bg)] transition-[width,background-color] duration-200 ease-out ${
          sidebarCollapsed ? "w-16" : "w-64"
        }`}
      >
        <button
          type="button"
          data-app-sidebar-toggle
          onClick={() => setSidebarCollapsed((value) => !value)}
          title={sidebarCollapsed ? "展开侧边栏" : "收起侧边栏"}
          aria-label={sidebarCollapsed ? "展开侧边栏" : "收起侧边栏"}
          aria-expanded={!sidebarCollapsed}
          className="absolute right-0 top-1/2 z-40 flex h-6 w-6 -translate-y-1/2 translate-x-1/2 items-center justify-center rounded-pill bg-[var(--sidebar-bg)] text-[var(--sidebar-text)] shadow-[0_0_0_1px_var(--sidebar-border)] transition-colors hover:bg-[var(--sidebar-bg-hover)] hover:text-[var(--sidebar-text)]"
        >
          <svg
            className="h-3.5 w-3.5"
            viewBox="0 0 24 24"
            fill="currentColor"
            aria-hidden="true"
          >
            <path
              d={
                sidebarCollapsed
                  ? "M8.5 4.5L18 12l-9.5 7.5V4.5Z"
                  : "M15.5 4.5L6 12l9.5 7.5V4.5Z"
              }
            />
          </svg>
        </button>

        <div
          className={`py-4 ${sidebarCollapsed ? "flex justify-center" : "px-4"}`}
        >
          <BrandLogo compact={sidebarCollapsed} />
        </div>

        <nav className="flex-1 space-y-1 px-2">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setView(item.id)}
              title={sidebarCollapsed ? item.label : undefined}
              aria-label={item.label}
              className={navButtonClass(view === item.id)}
            >
              <NavIcon
                name={item.icon}
                className={
                  view === item.id ? item.activeIconClass : ""
                }
              />
              {sidebarCollapsed ? null : <span>{item.label}</span>}
            </button>
          ))}
        </nav>

        <div className="space-y-1 px-2 pb-3">
          <button
            type="button"
            onClick={() => setView("settings")}
            title={sidebarCollapsed ? "系统设置" : undefined}
            aria-label="系统设置"
            className={navButtonClass(view === "settings")}
          >
            <NavIcon name="settings" />
            {sidebarCollapsed ? null : <span>系统设置</span>}
          </button>
          <button
            type="button"
            onClick={cycleTheme}
            title="切换主题"
            aria-label="切换主题"
            className={`flex w-full items-center py-2.5 text-title text-[var(--sidebar-text-secondary)] transition-colors hover:bg-[var(--sidebar-bg-hover)] hover:text-[var(--sidebar-text)] ${
              sidebarCollapsed ? "justify-center px-0" : "gap-3 px-3"
            }`}
          >
            <NavIcon name="theme" />
            {sidebarCollapsed ? null : <span>切换主题</span>}
          </button>
        </div>
      </aside>

      <main className="relative min-w-0 flex-1 overflow-hidden bg-canvas">
        {view === "settings" ? (
          <SettingsPage />
        ) : view === "ops" ? (
          <ObservabilityPage />
        ) : view === "domain" ? (
          <DomainEvolutionPage
            onOpenSettings={() => setView("settings")}
            onActiveDomainChange={setDomainPageDomain}
            requestedTab={domainTabRequest}
          />
        ) : view === "graph" ? (
          <GraphPage
            onOpenDomains={() => setView("domain")}
            onActiveDomainChange={setGraphDomain}
          />
        ) : (
          <BriefingPage />
        )}
        <AtlasPanel
          onOpenSettings={() => setView("settings")}
          onOpenCandidates={openCandidateCenter}
          contextDomain={
            view === "graph"
              ? graphDomain
              : view === "domain"
                ? domainPageDomain
                : null
          }
        />
      </main>
    </div>
  );
}
