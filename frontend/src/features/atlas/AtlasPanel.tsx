import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useToast } from "../../components/Toast";
import { api, streamAtlasChat } from "../../lib/api";
import type {
  AtlasAction,
  AtlasActionDecision,
  AtlasMessage,
  AtlasPendingAction,
  AtlasSessionSummary,
  AtlasStreamEvent,
  ProposalReceipt,
} from "../../lib/types";
import { useProviders } from "../providers/queries";
import { AtlasActionCard } from "./AtlasActionCard";
import { AtlasModelSelector } from "./AtlasModelSelector";
import { AtlasPendingTray } from "./AtlasPendingTray";
import {
  ProposalReceiptCard,
  SystemEventRow,
  type CandidateCenterTarget,
} from "./AtlasProposalCard";
import { CopyMessageButton } from "./CopyMessageButton";
import { MarkdownMessage } from "./MarkdownMessage";
import {
  atlasPendingQueryKey,
  usePendingActions,
} from "./queries";

export interface AtlasContextDomain {
  id: string;
  name: string;
}

interface AtlasPanelProps {
  onOpenSettings: () => void;
  onOpenCandidates?: (target: CandidateCenterTarget) => void;
  contextDomain?: AtlasContextDomain | null;
}

interface Point {
  x: number;
  y: number;
}

interface DialogSize {
  w: number;
  h: number;
}

type ResizeEdge = "right" | "top" | "bottom" | "bottom-right";

const LEGACY_BALL_POS_KEY = "techatlas_atlas_pos";
const BALL_HINT_DISMISSED_KEY = "techatlas_atlas_ball_hint_dismissed";
const DIALOG_POS_KEY = "techatlas_atlas_dialog_pos";
const DIALOG_SIZE_KEY = "techatlas_atlas_dialog_size";
const SIDEBAR_COLLAPSED_KEY = "techatlas_atlas_sidebar_collapsed";
const BALL_SIZE = 56;
const BALL_MARGIN = 10;
const BALL_GAP = 14;
const BALL_SIDEBAR_GAP = 40;
const DRAG_THRESHOLD = 4;
const DIALOG_MIN_WIDTH_EXPANDED = 560;
const DIALOG_MIN_WIDTH_COLLAPSED = 420;
const DIALOG_MIN_HEIGHT = 420;
const DIALOG_DEFAULT_WIDTH = 680;
const DIALOG_DEFAULT_HEIGHT = 620;
const DIALOG_VIEWPORT_MARGIN = 16;
const DIALOG_DRAG_IGNORE_SELECTOR =
  'button, a, input, textarea, select, [contenteditable="true"], [role="button"], [data-no-drag]';
const INPUT_MAX_HEIGHT = 160;
const INPUT_SINGLE_LINE_HEIGHT = 36;

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}

function clampBallPoint(point: Point): Point {
  return {
    x: clamp(
      point.x,
      BALL_MARGIN,
      Math.max(BALL_MARGIN, window.innerWidth - BALL_SIZE - BALL_GAP),
    ),
    y: clamp(
      point.y,
      BALL_MARGIN,
      Math.max(BALL_MARGIN, window.innerHeight - BALL_SIZE - BALL_GAP),
    ),
  };
}

// The ball's initial anchor is measured from the app sidebar toggle: its
// center sits on the sidebar's right edge and on the dot that vertically
// centers the toggle. The ball keeps a fixed gap from that edge.
function measureSidebarBallAnchor(): Point | null {
  const toggle = document.querySelector<HTMLElement>(
    "[data-app-sidebar-toggle]",
  );
  if (!toggle) return null;
  const rect = toggle.getBoundingClientRect();
  return clampBallPoint({
    x: rect.left + rect.width / 2 + BALL_SIDEBAR_GAP,
    y: rect.top + rect.height / 2 - BALL_SIZE / 2,
  });
}

function readStoredPoint(key: string): Point | null {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as unknown;
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as Point).x === "number" &&
      typeof (parsed as Point).y === "number"
    ) {
      return { x: (parsed as Point).x, y: (parsed as Point).y };
    }
  } catch {
    // Ignore malformed persisted positions.
  }
  return null;
}

function readStoredDialogSize(): DialogSize | null {
  try {
    const raw = window.localStorage.getItem(DIALOG_SIZE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as unknown;
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as DialogSize).w === "number" &&
      typeof (parsed as DialogSize).h === "number"
    ) {
      return { w: (parsed as DialogSize).w, h: (parsed as DialogSize).h };
    }
  } catch {
    // Ignore malformed persisted sizes.
  }
  return null;
}

function readStoredSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function clampDialogSize(size: DialogSize, collapsed: boolean): DialogSize {
  const maxW = Math.max(0, window.innerWidth - DIALOG_VIEWPORT_MARGIN * 2);
  const maxH = Math.max(0, window.innerHeight - DIALOG_VIEWPORT_MARGIN * 2);
  const minW = Math.min(
    collapsed ? DIALOG_MIN_WIDTH_COLLAPSED : DIALOG_MIN_WIDTH_EXPANDED,
    maxW,
  );
  const minH = Math.min(DIALOG_MIN_HEIGHT, maxH);
  return {
    w: clamp(size.w, minW, maxW),
    h: clamp(size.h, minH, maxH),
  };
}

function tempMessageId(): number {
  return -Date.now() - Math.floor(Math.random() * 1000);
}

let draftCounter = 0;

function newDraftKey(): string {
  draftCounter += 1;
  return `draft_${Date.now()}_${draftCounter}`;
}

export function AtlasPanel({
  onOpenSettings,
  onOpenCandidates,
  contextDomain = null,
}: AtlasPanelProps) {
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const pendingQuery = usePendingActions();
  const pendingItems = pendingQuery.data?.items ?? [];
  const pendingTotal = pendingQuery.data?.total ?? 0;
  const providersQuery = useProviders();
  const available = providersQuery.data?.available_models ?? [];
  const invalidateProposalData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: ["knowledge-candidates"],
    });
    void queryClient.invalidateQueries({ queryKey: ["evolution"] });
    void queryClient.invalidateQueries({ queryKey: ["domains"] });
    void queryClient.invalidateQueries({ queryKey: ["graph"] });
  }, [queryClient]);
  const [open, setOpen] = useState(false);
  const [pendingTrayOpen, setPendingTrayOpen] = useState(false);
  const [pendingScrollActionId, setPendingScrollActionId] =
    useState<string | null>(null);
  const [contextCleared, setContextCleared] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [sessions, setSessions] = useState<AtlasSessionSummary[]>([]);
  const [messages, setMessages] = useState<AtlasMessage[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeKey, setActiveKey] = useState<string>(newDraftKey);
  const activeKeyRef = useRef(activeKey);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [inputMultiline, setInputMultiline] = useState(false);
  const [deletingSession, setDeletingSession] = useState(false);
  const [ballPos, setBallPos] = useState<Point | null>(null);
  // First-visit onboarding: the ball hint stays visible until the user drags
  // or double-clicks the ball once. Persisted so returning users only get the
  // hover tooltip.
  const [ballHintPinned, setBallHintPinned] = useState(() => {
    try {
      return (
        window.localStorage.getItem(BALL_HINT_DISMISSED_KEY) !== "1"
      );
    } catch {
      return true;
    }
  });
  const [dialogPos, setDialogPos] = useState<Point | null>(() =>
    readStoredPoint(DIALOG_POS_KEY),
  );
  const [dialogSize, setDialogSize] = useState<DialogSize | null>(() => {
    const stored = readStoredDialogSize();
    return stored ? clampDialogSize(stored, readStoredSidebarCollapsed()) : null;
  });
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(
    readStoredSidebarCollapsed,
  );
  const [resizingEdge, setResizingEdge] = useState<ResizeEdge | null>(null);
  const [pendingDeleteSession, setPendingDeleteSession] = useState<{
    id: string;
    title: string;
  } | null>(null);

  const ballContainerRef = useRef<HTMLDivElement | null>(null);
  const dialogRef = useRef<HTMLElement | null>(null);
  const pendingDeleteRef = useRef(false);
  const streamAbortRef = useRef<Map<string, AbortController>>(
    new Map(),
  );
  const backgroundMessagesRef = useRef<Map<string, AtlasMessage[]>>(
    new Map(),
  );
  const backgroundStreamingRef = useRef<Set<string>>(new Set());
  const backgroundToolStatusRef = useRef<
    Map<string, string | null>
  >(new Map());
  const timelineRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const ballPosRef = useRef<Point | null>(ballPos);
  const ballMovedRef = useRef(false);
  const dialogPosRef = useRef<Point | null>(dialogPos);
  const dialogSizeRef = useRef<DialogSize | null>(dialogSize);
  const sidebarCollapsedRef = useRef(sidebarCollapsed);
  const preMaximizedRef = useRef<{
    pos: Point | null;
    size: DialogSize | null;
  } | null>(null);
  const dialogResizeRef = useRef<{
    edge: ResizeEdge;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    width: number;
    height: number;
  } | null>(null);
  const ballDragRef = useRef<{
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);
  const dialogDragRef = useRef<{
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    width: number;
    height: number;
    moved: boolean;
  } | null>(null);

  const dismissBallHint = useCallback(() => {
    setBallHintPinned(false);
    try {
      window.localStorage.setItem(BALL_HINT_DISMISSED_KEY, "1");
    } catch {
      // Ignore storage failures.
    }
  }, []);

  const currentModel = useMemo(
    () =>
      available.find(
        (model) => `${model.provider_id}:${model.model_id}` === selectedKey,
      ) ??
      available.find((model) => model.is_startup_default) ??
      available[0] ??
      null,
    [available, selectedKey],
  );

  const effectiveContext = contextCleared ? null : contextDomain;

  useEffect(() => {
    setContextCleared(false);
  }, [contextDomain?.id]);

  useEffect(() => {
    if (!pendingScrollActionId) return;
    const container = timelineRef.current;
    if (!container) return;
    const target = container.querySelector(
      `[data-atlas-action-id="${pendingScrollActionId}"]`,
    );
    if (!target) return;
    target.scrollIntoView({
      behavior: "smooth",
      block: "center",
    });
    setPendingScrollActionId(null);
  }, [pendingScrollActionId, messages, loadingMessages]);

  useEffect(() => {
    activeKeyRef.current = activeKey;
  }, [activeKey]);

  const updateMessagesForKey = (
    key: string,
    updater: (prev: AtlasMessage[]) => AtlasMessage[],
  ) => {
    if (activeKeyRef.current === key) {
      setMessages(updater);
      return;
    }
    const previous = backgroundMessagesRef.current.get(key) ?? [];
    backgroundMessagesRef.current.set(key, updater(previous));
  };

  const setStreamingForKey = (key: string, value: boolean) => {
    if (value) {
      backgroundStreamingRef.current.add(key);
    } else {
      backgroundStreamingRef.current.delete(key);
    }
    if (activeKeyRef.current === key) {
      setStreaming(value);
    }
  };

  const setToolStatusForKey = (
    key: string,
    value: string | null,
  ) => {
    backgroundToolStatusRef.current.set(key, value);
    if (activeKeyRef.current === key) {
      setToolStatus(value);
    }
  };

  // Grow the composer with its content up to a cap, then scroll inside it.
  // The single-line-vs-multiline decision is always measured at the single-line
  // width. Measuring at the current width would feed the layout change back into
  // itself: the expanded composer is wider, so text could appear to fit on one
  // line and collapse, only to wrap again in the pill layout.
  const resizeInput = useCallback(() => {
    const element = inputRef.current;
    if (!element) return;

    element.style.height = "auto";
    let wraps: boolean;
    if (inputMultiline) {
      const previousFlex = element.style.flex;
      const previousOrder = element.style.order;
      element.style.flex = "1 1 0%";
      element.style.order = "0";
      element.style.height = "auto";
      wraps = element.scrollHeight > INPUT_SINGLE_LINE_HEIGHT;
      element.style.flex = previousFlex;
      element.style.order = previousOrder;
    } else {
      wraps = element.scrollHeight > INPUT_SINGLE_LINE_HEIGHT;
    }

    element.style.height = "auto";
    const height = Math.min(element.scrollHeight, INPUT_MAX_HEIGHT);
    element.style.height = `${height}px`;
    element.style.overflowY =
      element.scrollHeight > INPUT_MAX_HEIGHT ? "auto" : "hidden";
    setInputMultiline(wraps);
  }, [inputMultiline]);

  useLayoutEffect(() => {
    if (open) resizeInput();
  }, [input, open, resizeInput]);

  // Re-measure when the dialog (or sidebar) changes the composer width and
  // therefore the line wrapping, even while the text itself is unchanged.
  useEffect(() => {
    if (!open) return;
    const element = inputRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    let lastWidth = element.clientWidth;
    const observer = new ResizeObserver(() => {
      if (element.clientWidth === lastWidth) return;
      lastWidth = element.clientWidth;
      resizeInput();
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [open, resizeInput]);

  const refreshSessions = useCallback(async () => {
    setLoadingSessions(true);
    try {
      const data = await api.listAtlasSessions();
      setSessions(data.sessions);
    } catch (caught) {
      showToast(
        caught instanceof Error ? caught.message : "加载历史会话失败。",
        "error",
      );
    } finally {
      setLoadingSessions(false);
    }
  }, [showToast]);

  const loadSession = useCallback(
    async (sessionId: string) => {
      setLoadingMessages(true);
      try {
        const detail = await api.getAtlasSession(sessionId);
        activeKeyRef.current = sessionId;
        setActiveKey(sessionId);
        setActiveSessionId(sessionId);
        const liveMessages =
          backgroundMessagesRef.current.get(sessionId);
        if (liveMessages && backgroundStreamingRef.current.has(sessionId)) {
          setMessages(liveMessages);
        } else {
          setMessages(detail.messages);
          backgroundMessagesRef.current.set(
            sessionId,
            detail.messages,
          );
        }
        setStreaming(backgroundStreamingRef.current.has(sessionId));
        setToolStatus(
          backgroundToolStatusRef.current.get(sessionId) ?? null,
        );
      } catch (caught) {
        showToast(
          caught instanceof Error ? caught.message : "加载会话失败。",
          "error",
        );
        const key = newDraftKey();
        activeKeyRef.current = key;
        setActiveKey(key);
        setActiveSessionId(null);
        setMessages([]);
        setStreaming(false);
        setToolStatus(null);
        await refreshSessions();
      } finally {
        setLoadingMessages(false);
      }
    },
    [refreshSessions, showToast],
  );

  // System events and proposal receipts are persisted asynchronously by the
  // backend. Poll the open, idle session so they appear without a reload.
  useEffect(() => {
    if (!open || !activeSessionId || streaming) return;
    let active = true;
    const sessionId = activeSessionId;
    const timer = window.setInterval(() => {
      void api
        .getAtlasSession(sessionId)
        .then((detail) => {
          if (
            !active ||
            activeKeyRef.current !== sessionId ||
            backgroundStreamingRef.current.has(sessionId)
          ) {
            return;
          }
          const cached =
            backgroundMessagesRef.current.get(sessionId) ?? [];
          const cachedIds = new Set(
            cached.map((message) => message.message_id),
          );
          const hasNewAuxiliary = detail.messages.some(
            (message) =>
              !cachedIds.has(message.message_id) &&
              (message.kind === "SYSTEM_EVENT" ||
                message.kind === "PROPOSAL_RESULT"),
          );
          backgroundMessagesRef.current.set(
            sessionId,
            detail.messages,
          );
          setMessages(detail.messages);
          if (hasNewAuxiliary) {
            invalidateProposalData();
          }
        })
        .catch(() => {
          // Polling is best-effort; the panel keeps its last snapshot.
        });
    }, 6_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [
    activeSessionId,
    invalidateProposalData,
    open,
    streaming,
  ]);

  // Initialize from the effective startup default once providers load, and
  // fall back only when the current runtime selection has disappeared. A
  // startup-default change alone must not switch the current session.
  useEffect(() => {
    if (!available.length) {
      setSelectedKey(null);
      return;
    }
    if (
      selectedKey &&
      available.some(
        (model) =>
          `${model.provider_id}:${model.model_id}` === selectedKey,
      )
    ) {
      return;
    }
    const next =
      available.find((model) => model.is_startup_default) ?? available[0];
    setSelectedKey(`${next.provider_id}:${next.model_id}`);
  }, [available, selectedKey]);

  useEffect(() => {
    ballPosRef.current = ballPos;
  }, [ballPos]);

  // Every load / refresh resets the ball to the sidebar anchor. Dragging only
  // lasts for the current session, so no coordinates are persisted anymore.
  useLayoutEffect(() => {
    const anchor = measureSidebarBallAnchor();
    if (!anchor) return;
    ballPosRef.current = anchor;
    setBallPos(anchor);
    try {
      window.localStorage.removeItem(LEGACY_BALL_POS_KEY);
    } catch {
      // Ignore storage failures.
    }
  }, []);

  // Keep the untouched ball anchored to the sidebar edge as it collapses,
  // expands, or the viewport height changes.
  useEffect(() => {
    if (typeof ResizeObserver === "undefined") return;
    const toggle = document.querySelector<HTMLElement>(
      "[data-app-sidebar-toggle]",
    );
    const sidebar = toggle?.closest("aside");
    if (!sidebar) return;
    const observer = new ResizeObserver(() => {
      if (ballMovedRef.current) return;
      const anchor = measureSidebarBallAnchor();
      if (!anchor) return;
      ballPosRef.current = anchor;
      setBallPos(anchor);
    });
    observer.observe(sidebar);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    dialogPosRef.current = dialogPos;
  }, [dialogPos]);

  useEffect(() => {
    dialogSizeRef.current = dialogSize;
  }, [dialogSize]);

  useEffect(() => {
    sidebarCollapsedRef.current = sidebarCollapsed;
  }, [sidebarCollapsed]);

  useEffect(() => {
    try {
      window.localStorage.setItem(
        SIDEBAR_COLLAPSED_KEY,
        sidebarCollapsed ? "1" : "0",
      );
    } catch {
      // Persisting the sidebar state is best effort.
    }
  }, [sidebarCollapsed]);

  useEffect(() => {
    if (!dialogSize) return;
    const timer = window.setTimeout(() => {
      try {
        window.localStorage.setItem(
          DIALOG_SIZE_KEY,
          JSON.stringify(dialogSize),
        );
      } catch {
        // Persisting the dialog size is best effort.
      }
    }, 200);
    return () => window.clearTimeout(timer);
  }, [dialogSize]);

  useEffect(() => {
    if (!resizingEdge) return;
    document.body.style.cursor =
      resizingEdge === "right"
        ? "ew-resize"
        : resizingEdge === "bottom-right"
          ? "nwse-resize"
          : "ns-resize";
    document.body.classList.add("atlas-dialog-resizing");
    return () => {
      document.body.style.cursor = "";
      document.body.classList.remove("atlas-dialog-resizing");
    };
  }, [resizingEdge]);

  useEffect(() => {
    try {
      // Chat history now lives in SQLite; remove the pre-migration copy.
      window.localStorage.removeItem("techatlas_atlas_sessions");
    } catch {
      // Ignore storage failures.
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void refreshSessions();
  }, [open, refreshSessions]);

  useEffect(
    () => () => {
      streamAbortRef.current.forEach((controller) =>
        controller.abort(),
      );
      streamAbortRef.current.clear();
    },
    [],
  );

  useEffect(() => {
    pendingDeleteRef.current = pendingDeleteSession !== null;
  }, [pendingDeleteSession]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !pendingDeleteRef.current) {
        setMaximized(false);
        setOpen(false);
      }
    };
    const focusTimer = window.setTimeout(
      () => inputRef.current?.focus(),
      100,
    );
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  useEffect(() => {
    if (!pendingDeleteSession) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPendingDeleteSession(null);
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [pendingDeleteSession]);

  useEffect(() => {
    if (!open) {
      setPendingDeleteSession(null);
      setMaximized(false);
    }
  }, [open]);

  useEffect(() => {
    const timeline = timelineRef.current;
    if (timeline) timeline.scrollTop = timeline.scrollHeight;
  }, [messages, open, toolStatus]);

  // Globally track ball / dialog drags so the pointer can leave the element.
  useEffect(() => {
    const handleMouseMove = (event: MouseEvent) => {
      const ballDrag = ballDragRef.current;
      if (ballDrag) {
        const dx = event.clientX - ballDrag.startX;
        const dy = event.clientY - ballDrag.startY;
        if (!ballDrag.moved && Math.hypot(dx, dy) > DRAG_THRESHOLD) {
          ballDrag.moved = true;
          dismissBallHint();
        }
        if (ballDrag.moved) {
          ballMovedRef.current = true;
          const next = clampBallPoint({
            x: ballDrag.originX + dx,
            y: ballDrag.originY + dy,
          });
          ballPosRef.current = next;
          setBallPos(next);
        }
      }

      const dialogResize = dialogResizeRef.current;
      if (dialogResize) {
        event.preventDefault();
        const dx = event.clientX - dialogResize.startX;
        const dy = event.clientY - dialogResize.startY;
        const margin = DIALOG_VIEWPORT_MARGIN;
        const maxW = Math.max(0, window.innerWidth - margin * 2);
        const maxH = Math.max(0, window.innerHeight - margin * 2);
        const minW = Math.min(
          sidebarCollapsedRef.current
            ? DIALOG_MIN_WIDTH_COLLAPSED
            : DIALOG_MIN_WIDTH_EXPANDED,
          maxW,
        );
        const minH = Math.min(DIALOG_MIN_HEIGHT, maxH);
        let x = dialogResize.originX;
        let y = dialogResize.originY;
        let w = dialogResize.width;
        let h = dialogResize.height;

        if (
          dialogResize.edge === "right" ||
          dialogResize.edge === "bottom-right"
        ) {
          w = clamp(
            dialogResize.width + dx,
            minW,
            Math.max(minW, window.innerWidth - margin - x),
          );
        }
        if (
          dialogResize.edge === "bottom" ||
          dialogResize.edge === "bottom-right"
        ) {
          h = clamp(
            dialogResize.height + dy,
            minH,
            Math.max(minH, window.innerHeight - margin - y),
          );
        }
        if (dialogResize.edge === "top") {
          const bottom = dialogResize.originY + dialogResize.height;
          const nextTop = clamp(
            dialogResize.originY + dy,
            0,
            Math.max(0, bottom - minH),
          );
          y = nextTop;
          h = bottom - nextTop;
        }

        const nextPos = { x, y };
        const nextSize = { w, h };
        dialogPosRef.current = nextPos;
        dialogSizeRef.current = nextSize;
        setDialogPos(nextPos);
        setDialogSize(nextSize);
      }

      const dialogDrag = dialogDragRef.current;
      if (dialogDrag) {
        const dx = event.clientX - dialogDrag.startX;
        const dy = event.clientY - dialogDrag.startY;
        if (!dialogDrag.moved && Math.hypot(dx, dy) > DRAG_THRESHOLD) {
          dialogDrag.moved = true;
          window.getSelection()?.removeAllRanges();
          document.body.classList.add("atlas-dialog-dragging");
        }
        if (dialogDrag.moved) {
          event.preventDefault();
          const next = {
            x: clamp(
              dialogDrag.originX + dx,
              0,
              Math.max(0, window.innerWidth - dialogDrag.width),
            ),
            y: clamp(
              dialogDrag.originY + dy,
              0,
              Math.max(0, window.innerHeight - dialogDrag.height),
            ),
          };
          dialogPosRef.current = next;
          setDialogPos(next);
        }
      }
    };

    const handleMouseUp = () => {
      if (ballDragRef.current) {
        ballDragRef.current = null;
      }

      if (dialogDragRef.current) {
        document.body.classList.remove("atlas-dialog-dragging");
        if (dialogDragRef.current.moved && dialogPosRef.current) {
          try {
            window.localStorage.setItem(
              DIALOG_POS_KEY,
              JSON.stringify(dialogPosRef.current),
            );
          } catch {
            // Ignore storage failures.
          }
        }
        dialogDragRef.current = null;
      }

      if (dialogResizeRef.current) {
        dialogResizeRef.current = null;
        setResizingEdge(null);
        try {
          if (dialogPosRef.current) {
            window.localStorage.setItem(
              DIALOG_POS_KEY,
              JSON.stringify(dialogPosRef.current),
            );
          }
          if (dialogSizeRef.current) {
            window.localStorage.setItem(
              DIALOG_SIZE_KEY,
              JSON.stringify(dialogSizeRef.current),
            );
          }
        } catch {
          // Ignore storage failures.
        }
      }
    };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
      document.body.classList.remove("atlas-dialog-dragging");
    };
  }, [dismissBallHint]);

  // Keep both draggable surfaces inside the viewport on resize.
  useEffect(() => {
    const handleResize = () => {
      setBallPos((prev) => {
        if (!prev) return prev;
        const next = clampBallPoint(prev);
        return next.x === prev.x && next.y === prev.y ? prev : next;
      });

      const dialog = dialogRef.current;
      if (!dialog) return;
      const rect = dialog.getBoundingClientRect();
      const currentSize = dialogSizeRef.current;
      const clampedSize = currentSize
        ? clampDialogSize(currentSize, sidebarCollapsedRef.current)
        : { w: rect.width, h: rect.height };
      if (
        currentSize &&
        (clampedSize.w !== currentSize.w || clampedSize.h !== currentSize.h)
      ) {
        dialogSizeRef.current = clampedSize;
        setDialogSize(clampedSize);
      }
      setDialogPos((prev) => {
        if (!prev) return prev;
        const next = {
          x: clamp(prev.x, 0, Math.max(0, window.innerWidth - clampedSize.w)),
          y: clamp(prev.y, 0, Math.max(0, window.innerHeight - clampedSize.h)),
        };
        return next.x === prev.x && next.y === prev.y ? prev : next;
      });
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  // Re-clamp persisted geometry once its rendered size is known, including
  // when the history sidebar expands back to its 560px minimum width.
  useEffect(() => {
    if (!open) return;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const rect = dialog.getBoundingClientRect();
    const currentSize = dialogSizeRef.current;
    const nextSize = currentSize
      ? clampDialogSize(currentSize, sidebarCollapsed)
      : null;
    const width = nextSize?.w ?? rect.width;
    const height = nextSize?.h ?? rect.height;
    if (
      nextSize &&
      currentSize &&
      (nextSize.w !== currentSize.w || nextSize.h !== currentSize.h)
    ) {
      dialogSizeRef.current = nextSize;
      setDialogSize(nextSize);
    }
    setDialogPos((prev) => {
      if (!prev) return prev;
      const next = {
        x: clamp(prev.x, 0, Math.max(0, window.innerWidth - width)),
        y: clamp(prev.y, 0, Math.max(0, window.innerHeight - height)),
      };
      return next.x === prev.x && next.y === prev.y ? prev : next;
    });
  }, [open, sidebarCollapsed]);

  const openSettings = () => {
    setMaximized(false);
    setOpen(false);
    onOpenSettings();
  };

  const startNewSession = () => {
    if (streaming) {
      backgroundMessagesRef.current.set(
        activeKeyRef.current,
        messages,
      );
    }
    const key = newDraftKey();
    activeKeyRef.current = key;
    setActiveKey(key);
    setActiveSessionId(null);
    setMessages([]);
    setStreaming(false);
    setToolStatus(null);
    setInput("");
    inputRef.current?.focus();
  };

  const selectSession = (sessionId: string) => {
    if (activeKeyRef.current === sessionId) {
      inputRef.current?.focus();
      return;
    }
    if (streaming) {
      backgroundMessagesRef.current.set(
        activeKeyRef.current,
        messages,
      );
    }
    setMessages([]);
    setStreaming(backgroundStreamingRef.current.has(sessionId));
    setToolStatus(
      backgroundToolStatusRef.current.get(sessionId) ?? null,
    );
    void loadSession(sessionId);
    inputRef.current?.focus();
  };

  const requestDeleteSession = (session: AtlasSessionSummary) => {
    if (streamAbortRef.current.has(session.session_id)) {
      showToast("会话正在生成回答，暂时不能删除。", "error");
      return;
    }
    setPendingDeleteSession({
      id: session.session_id,
      title: session.title || "未命名会话",
    });
  };

  const confirmDeleteSession = async () => {
    if (!pendingDeleteSession || deletingSession) return;
    const sessionId = pendingDeleteSession.id;
    setDeletingSession(true);
    try {
      await api.deleteAtlasSession(sessionId);
      setSessions((prev) =>
        prev.filter((session) => session.session_id !== sessionId),
      );
      backgroundMessagesRef.current.delete(sessionId);
      backgroundStreamingRef.current.delete(sessionId);
      backgroundToolStatusRef.current.delete(sessionId);
      streamAbortRef.current.delete(sessionId);
      if (
        activeKeyRef.current === sessionId ||
        activeSessionId === sessionId
      ) {
        const key = newDraftKey();
        activeKeyRef.current = key;
        setActiveKey(key);
        setActiveSessionId(null);
        setMessages([]);
        setStreaming(false);
        setToolStatus(null);
      }
      setPendingDeleteSession(null);
      void queryClient.invalidateQueries({
        queryKey: atlasPendingQueryKey,
      });
      showToast("已删除会话", "success");
    } catch (caught) {
      showToast(
        caught instanceof Error ? caught.message : "删除会话失败。",
        "error",
      );
    } finally {
      setDeletingSession(false);
    }
  };

  const executeAction = async (
    actionId: string,
    decision: AtlasActionDecision,
    correctedText?: string | null,
    activeDomainIds?: string[] | null,
  ) => {
    const updated = await api.executeAtlasAction(
      actionId,
      decision,
      correctedText,
      activeDomainIds,
    );
    setMessages((prev) =>
      prev.map((message) =>
        message.action?.action_id === actionId
          ? { ...message, action: updated }
          : message,
      ),
    );
    showToast(
      updated.status === "CANCELLED"
        ? "已取消该动作"
        : updated.status === "RUNNING" && updated.job_id
          ? "已提交后台任务，可继续对话"
          : "动作已执行",
      "success",
    );
    void queryClient.invalidateQueries({
      queryKey: atlasPendingQueryKey,
    });
    await refreshSessions();
    return updated;
  };

  const openPendingAction = (item: AtlasPendingAction) => {
    setPendingTrayOpen(false);
    setPendingScrollActionId(item.action_id);
    if (activeSessionId !== item.session_id) {
      void loadSession(item.session_id);
    }
  };

  const handleBallMouseDown = (event: ReactMouseEvent<HTMLButtonElement>) => {
    if (event.button !== 0) return;
    const container = ballContainerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    ballDragRef.current = {
      startX: event.clientX,
      startY: event.clientY,
      originX: rect.left,
      originY: rect.top,
      moved: false,
    };
    event.preventDefault();
  };

  const handleDialogDragStart = (event: ReactMouseEvent<HTMLElement>) => {
    if (event.button !== 0 || maximized) return;
    if (
      (event.target as HTMLElement).closest(DIALOG_DRAG_IGNORE_SELECTOR)
    ) {
      return;
    }
    const dialog = dialogRef.current;
    if (!dialog) return;
    const rect = dialog.getBoundingClientRect();
    dialogDragRef.current = {
      startX: event.clientX,
      startY: event.clientY,
      originX: rect.left,
      originY: rect.top,
      width: rect.width,
      height: rect.height,
      moved: false,
    };
  };

  const toggleSidebar = () => {
    setSidebarCollapsed((prev) => !prev);
  };

  const toggleMaximized = () => {
    if (!maximized) {
      const rect = dialogRef.current?.getBoundingClientRect();
      preMaximizedRef.current = {
        pos:
          dialogPosRef.current ??
          (rect ? { x: rect.left, y: rect.top } : null),
        size:
          dialogSizeRef.current ??
          (rect ? { w: rect.width, h: rect.height } : null),
      };
      setMaximized(true);
      return;
    }

    const previous = preMaximizedRef.current;
    if (previous?.size) {
      const restored = clampDialogSize(
        previous.size,
        sidebarCollapsedRef.current,
      );
      setDialogSize(restored);
      if (previous.pos) {
        setDialogPos({
          x: clamp(
            previous.pos.x,
            0,
            Math.max(0, window.innerWidth - restored.w),
          ),
          y: clamp(
            previous.pos.y,
            0,
            Math.max(0, window.innerHeight - restored.h),
          ),
        });
      }
    } else if (previous?.pos) {
      setDialogPos(previous.pos);
    }
    setMaximized(false);
  };

  const closeDialog = () => {
    setMaximized(false);
    setOpen(false);
  };

  const openCandidateCenter = (target: CandidateCenterTarget) => {
    if (!onOpenCandidates) {
      showToast("请到领域演化页查看候选中心。", "info");
      return;
    }
    closeDialog();
    onOpenCandidates(target);
  };

  const toggleDialog = () => {
    dismissBallHint();
    if (open) {
      closeDialog();
      return;
    }
    setOpen(true);
  };

  const startDialogResize = (
    event: ReactMouseEvent<HTMLDivElement>,
    edge: ResizeEdge,
  ) => {
    if (event.button !== 0 || maximized) return;
    event.preventDefault();
    event.stopPropagation();
    const dialog = dialogRef.current;
    if (!dialog) return;
    const rect = dialog.getBoundingClientRect();
    const nextPos = { x: rect.left, y: rect.top };
    const nextSize = { w: rect.width, h: rect.height };
    dialogPosRef.current = nextPos;
    dialogSizeRef.current = nextSize;
    setDialogPos(nextPos);
    setDialogSize(nextSize);
    dialogResizeRef.current = {
      edge,
      startX: event.clientX,
      startY: event.clientY,
      originX: rect.left,
      originY: rect.top,
      width: rect.width,
      height: rect.height,
    };
    setResizingEdge(edge);
  };

  const resetDialogSize = (event: ReactMouseEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    const dialog = dialogRef.current;
    if (!dialog) return;
    const rect = dialog.getBoundingClientRect();
    const width = Math.min(
      DIALOG_DEFAULT_WIDTH,
      Math.max(0, window.innerWidth - DIALOG_VIEWPORT_MARGIN * 2),
    );
    const height = Math.min(
      DIALOG_DEFAULT_HEIGHT,
      Math.max(0, window.innerHeight - DIALOG_VIEWPORT_MARGIN * 2),
    );
    const originX = dialogPosRef.current?.x ?? rect.left;
    const originY = dialogPosRef.current?.y ?? rect.top;
    const nextPos = {
      x: clamp(originX, 0, Math.max(0, window.innerWidth - width)),
      y: clamp(originY, 0, Math.max(0, window.innerHeight - height)),
    };
    const nextSize = { w: width, h: height };
    dialogPosRef.current = nextPos;
    dialogSizeRef.current = nextSize;
    setDialogPos(nextPos);
    setDialogSize(nextSize);
    try {
      window.localStorage.setItem(DIALOG_POS_KEY, JSON.stringify(nextPos));
      window.localStorage.setItem(DIALOG_SIZE_KEY, JSON.stringify(nextSize));
    } catch {
      // Ignore storage failures.
    }
  };

  const handleInputKeyDown = (
    event: ReactKeyboardEvent<HTMLTextAreaElement>,
  ) => {
    if (event.key !== "Enter" || event.shiftKey) return;
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = input.trim();
    if (!text || streaming || loadingMessages) return;
    if (!currentModel) {
      showToast(
        "尚未配置可用模型，请先在系统设置 > 模型与密钥中连接供应商。",
        "error",
      );
      openSettings();
      return;
    }
    if (streamAbortRef.current.size >= 2) {
      showToast(
        "最多同时进行 2 个对话，请等待其中一个完成后再发送。",
        "info",
      );
      return;
    }

    const requestKey = activeKeyRef.current;
    const requestSessionId = activeSessionId;
    const placeholderId = tempMessageId();
    const userMessageId = tempMessageId();
    const userMessage: AtlasMessage = {
      message_id: userMessageId,
      role: "user",
      content: text,
      kind: "CHAT",
      provider_id: null,
      model_id: null,
      model_display_name: null,
      metadata: {},
      action: null,
    };
    const assistantMessage: AtlasMessage = {
      message_id: placeholderId,
      role: "assistant",
      content: "",
      kind: "CHAT",
      provider_id: currentModel.provider_id,
      model_id: currentModel.model_id,
      model_display_name: currentModel.display_name,
      metadata: {},
      action: null,
    };
    updateMessagesForKey(requestKey, (prev) => [
      ...prev,
      userMessage,
      assistantMessage,
    ]);
    setInput("");
    setStreamingForKey(requestKey, true);
    setToolStatusForKey(requestKey, null);

    const controller = new AbortController();
    streamAbortRef.current.set(requestKey, controller);
    let streamKey = requestKey;
    let streamedSessionId = requestSessionId;

    const onEvent = (event: AtlasStreamEvent) => {
      const data = event.data;
      switch (event.type) {
        case "session.created": {
          const sessionId = String(data.session_id ?? "");
          if (!sessionId) return;
          if (streamKey !== sessionId) {
            const previousKey = streamKey;
            const cached =
              backgroundMessagesRef.current.get(previousKey);
            if (cached) {
              backgroundMessagesRef.current.delete(previousKey);
              backgroundMessagesRef.current.set(
                sessionId,
                cached,
              );
            }
            if (
              backgroundStreamingRef.current.delete(previousKey)
            ) {
              backgroundStreamingRef.current.add(sessionId);
            }
            const tool =
              backgroundToolStatusRef.current.get(previousKey);
            if (tool !== undefined) {
              backgroundToolStatusRef.current.delete(previousKey);
              backgroundToolStatusRef.current.set(sessionId, tool);
            }
            const existingController =
              streamAbortRef.current.get(previousKey);
            if (existingController) {
              streamAbortRef.current.delete(previousKey);
              streamAbortRef.current.set(
                sessionId,
                existingController,
              );
            }
            const wasActive =
              activeKeyRef.current === previousKey;
            streamKey = sessionId;
            if (wasActive) {
              activeKeyRef.current = sessionId;
              setActiveKey(sessionId);
              setActiveSessionId(sessionId);
            }
          }
          streamedSessionId = sessionId;
          setSessions((prev) => [
            {
              session_id: sessionId,
              title: String(data.title ?? "新会话"),
              created_at: (data.created_at as string | null) ?? null,
              updated_at: (data.updated_at as string | null) ?? null,
            },
            ...prev.filter((item) => item.session_id !== sessionId),
          ]);
          return;
        }
        case "answer.delta": {
          const delta = String(data.text ?? "");
          if (!delta) return;
          updateMessagesForKey(streamKey, (prev) =>
            prev.map((message) =>
              message.message_id === placeholderId
                ? { ...message, content: message.content + delta }
                : message,
            ),
          );
          return;
        }
        case "tool.start": {
          setToolStatusForKey(
            streamKey,
            `正在调用 ${String(data.tool_name ?? "系统能力")}…`,
          );
          return;
        }
        case "tool.end": {
          setToolStatusForKey(streamKey, null);
          return;
        }
        case "proposal.created": {
          const receipt = data as ProposalReceipt;
          const receiptMessage: AtlasMessage = {
            message_id:
              typeof data.message_id === "number"
                ? data.message_id
                : tempMessageId(),
            role: "assistant",
            content: String(
              data.message ?? "提案已提交，等待候选中心确认。",
            ),
            kind: "PROPOSAL_RESULT",
            provider_id: currentModel.provider_id,
            model_id: currentModel.model_id,
            model_display_name: currentModel.display_name,
            metadata: { receipt },
            action: null,
          };
          updateMessagesForKey(streamKey, (prev) => {
            const index = prev.findIndex(
              (message) => message.message_id === placeholderId,
            );
            if (index < 0) return [...prev, receiptMessage];
            return [
              ...prev.slice(0, index),
              receiptMessage,
              ...prev.slice(index),
            ];
          });
          invalidateProposalData();
          return;
        }
        case "action.proposed": {
          const actionId = String(data.action_id ?? "");
          if (!actionId) return;
          const savedAction =
            data.action && typeof data.action === "object"
              ? (data.action as AtlasAction)
              : null;
          const partialAction: AtlasAction = savedAction ?? {
            action_id: actionId,
            action_type: String(data.action_type ?? "ACTION"),
            status: String(data.status ?? "AWAITING_CONFIRMATION"),
            options: Array.isArray(data.options)
              ? data.options.map(String)
              : [],
            input: {},
            result: {
              ...data,
              fact_check_verdict: data.fact_check_verdict,
              summary: data.summary,
            },
            fact_check_record_id:
              (data.fact_check_record_id as string | null) ?? null,
            error_message: null,
            created_at: null,
            updated_at: null,
          };
          const actionMessage: AtlasMessage = {
            message_id:
              typeof data.message_id === "number"
                ? data.message_id
                : tempMessageId(),
            role: "assistant",
            content: String(
              data.summary ?? data.title ?? "已生成待确认动作。",
            ),
            kind: "ACTION",
            provider_id: currentModel.provider_id,
            model_id: currentModel.model_id,
            model_display_name: currentModel.display_name,
            metadata: {},
            action: partialAction,
          };
          updateMessagesForKey(streamKey, (prev) => {
            const index = prev.findIndex(
              (message) => message.message_id === placeholderId,
            );
            if (index < 0) return [...prev, actionMessage];
            return [
              ...prev.slice(0, index),
              actionMessage,
              ...prev.slice(index),
            ];
          });
          void api
            .getAtlasAction(actionId)
            .then((action) => {
              updateMessagesForKey(streamKey, (prev) =>
                prev.map((message) =>
                  message.action?.action_id === actionId
                    ? { ...message, action }
                    : message,
                ),
              );
            })
            .catch(() => undefined);
          void queryClient.invalidateQueries({
            queryKey: atlasPendingQueryKey,
          });
          return;
        }
        case "answer.completed": {
          const rawId = data.message_id;
          const messageId =
            typeof rawId === "number" ? rawId : null;
          updateMessagesForKey(streamKey, (prev) =>
            prev.flatMap((message) => {
              if (message.message_id !== placeholderId) return [message];
              if (!message.content.trim()) return [];
              return [
                {
                  ...message,
                  message_id: messageId ?? message.message_id,
                  model_display_name: String(
                    data.model_display_name ??
                      message.model_display_name ??
                      "",
                  ),
                },
              ];
            }),
          );
          setStreamingForKey(streamKey, false);
          setToolStatusForKey(streamKey, null);
          void refreshSessions();
          return;
        }
        case "error": {
          showToast(
            String(data.message ?? "对话处理失败，请稍后重试。"),
            "error",
          );
          updateMessagesForKey(streamKey, (prev) =>
            prev.filter(
              (message) => message.message_id !== placeholderId,
            ),
          );
          setStreamingForKey(streamKey, false);
          setToolStatusForKey(streamKey, null);
          return;
        }
        default:
          return;
      }
    };

    try {
      await streamAtlasChat(
        {
          session_id: requestSessionId,
          message: text,
          domain_id: effectiveContext?.id ?? undefined,
          model_override: {
            provider_id: currentModel.provider_id,
            model_id: currentModel.model_id,
          },
        },
        { onEvent, signal: controller.signal },
      );
    } catch (caught) {
      if (!(caught instanceof DOMException && caught.name === "AbortError")) {
        showToast(
          caught instanceof Error ? caught.message : "对话请求失败。",
          "error",
        );
        updateMessagesForKey(streamKey, (prev) =>
          prev.filter(
            (message) =>
              message.message_id !== placeholderId &&
              message.message_id !== userMessageId,
          ),
        );
      }
    } finally {
      if (streamAbortRef.current.get(streamKey) === controller) {
        streamAbortRef.current.delete(streamKey);
      }
      setStreamingForKey(streamKey, false);
      setToolStatusForKey(streamKey, null);
      if (streamedSessionId) {
        void refreshSessions();
      }
    }
  };

  const dialogStyle: CSSProperties | undefined = maximized
    ? { left: 0, top: 0, width: "100vw", height: "100vh" }
    : dialogPos || dialogSize
      ? {
          ...(dialogPos ? { left: dialogPos.x, top: dialogPos.y } : {}),
          ...(dialogSize ? { width: dialogSize.w, height: dialogSize.h } : {}),
        }
      : undefined;

  return (
    <>
      {open && (
        <section
          ref={dialogRef}
          onMouseDown={handleDialogDragStart}
          className={`atlas-dialog fixed z-[9998] flex overflow-hidden bg-surface shadow-2xl ${
            maximized
              ? "inset-0 h-screen w-screen max-h-none max-w-none rounded-none"
              : `h-[620px] max-h-[calc(100vh-32px)] w-[680px] max-w-[calc(100vw-32px)] cursor-grab rounded-none active:cursor-grabbing ${
                  dialogPos ? "" : "bottom-24 right-8"
                }`
          } ${sidebarCollapsed ? "atlas-dialog-sidebar-collapsed" : ""}`}
          style={dialogStyle}
        >
          {!sidebarCollapsed && (
            <aside className="flex w-[205px] shrink-0 flex-col bg-[var(--sidebar-bg)]">
              <div className="shrink-0 select-none p-3">
                <button
                  type="button"
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={startNewSession}
                  className="flex w-full items-center justify-center gap-1.5 rounded-control bg-surface px-3 py-2 text-body font-semibold text-primary transition-colors hover:bg-[var(--color-accent-soft-hover)] hover:text-[var(--color-accent)]"
                >
                  <svg
                    className="h-3.5 w-3.5"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                    aria-hidden="true"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth="2"
                      d="M12 4v16m8-8H4"
                    />
                  </svg>
                  <span>新建会话</span>
                </button>
              </div>

              <div className="flex shrink-0 items-center justify-between gap-2 px-3 pb-1.5">
                <span className="text-caption font-semibold text-muted">
                  历史会话
                </span>
                <button
                  type="button"
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={toggleSidebar}
                  className="-mr-1 flex h-6 w-6 items-center justify-center rounded-control text-muted transition-colors hover:bg-surface hover:text-primary"
                  title="折叠历史会话栏"
                  aria-label="折叠历史会话栏"
                >
                  <svg
                    className="h-3.5 w-3.5"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                    aria-hidden="true"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth="2"
                      d="M15 18l-6-6 6-6"
                    />
                  </svg>
                </button>
              </div>
              <div className="flex-1 space-y-1 overflow-y-auto px-2 pb-3 text-body">
                {loadingSessions && sessions.length === 0 ? (
                  <div className="px-2 py-4 text-center text-caption text-muted">
                    加载中…
                  </div>
                ) : sessions.length === 0 ? (
                  <div className="px-2 py-4 text-center text-caption text-muted">
                    暂无历史会话
                  </div>
                ) : (
                  sessions.map((session) => {
                    const active =
                      session.session_id === activeSessionId;
                    const title = session.title || "未命名会话";
                    return (
                      <div key={session.session_id} className="group relative">
                        <button
                          type="button"
                          onClick={() => selectSession(session.session_id)}
                          className={`flex w-full items-center rounded-control px-2.5 py-2 pr-8 text-left transition-colors ${
                            active
                              ? "font-semibold text-[var(--color-accent)]"
                              : "text-secondary hover:text-primary"
                          }`}
                        >
                          <span className="truncate text-body leading-snug">
                            {title}
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={() => requestDeleteSession(session)}
                          className="absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-control text-muted opacity-0 transition-opacity hover:bg-subtle hover:text-danger focus-visible:opacity-100 group-hover:opacity-100"
                          title="删除会话"
                          aria-label={`删除会话：${title}`}
                        >
                          <svg
                            className="h-3.5 w-3.5"
                            fill="none"
                            stroke="currentColor"
                            viewBox="0 0 24 24"
                            aria-hidden="true"
                          >
                            <path
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              strokeWidth="2"
                              d="M6 7h12M9 7V5a1 1 0 011-1h4a1 1 0 011 1v2m-8 0l1 12a1 1 0 001 1h6a1 1 0 001-1l1-12"
                            />
                          </svg>
                        </button>
                      </div>
                    );
                  })
                )}
              </div>
            </aside>
          )}

          <div className="relative flex min-w-0 flex-1 flex-col bg-surface">
            {sidebarCollapsed && (
              <button
                type="button"
                onMouseDown={(event) => event.stopPropagation()}
                onClick={toggleSidebar}
                className="absolute left-3 top-3 z-30 flex h-7 w-7 items-center justify-center rounded-control bg-surface text-muted transition-colors hover:bg-subtle hover:text-primary"
                title="展开历史会话栏"
                aria-label="展开历史会话栏"
              >
                <svg
                  className="h-3.5 w-3.5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  <rect x="3" y="4" width="18" height="16" rx="2" />
                  <path d="M9 4v16" />
                </svg>
              </button>
            )}

            <div className="absolute right-3 top-3 z-30 flex items-center gap-1">
              {pendingTotal > 0 && (
                <button
                  type="button"
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={() =>
                    setPendingTrayOpen((value) => !value)
                  }
                  className="flex h-7 items-center gap-1 rounded-control bg-surface px-2 text-caption font-semibold text-review transition-colors hover:bg-subtle"
                  aria-label={`查看待确认动作，共 ${pendingTotal} 个`}
                  title="查看待确认动作"
                >
                  待确认
                  <span className="flex h-4 min-w-4 items-center justify-center rounded-pill bg-[var(--status-danger)] px-1 text-caption font-semibold text-[var(--text-on-solid)]">
                    {pendingTotal > 99 ? "99+" : pendingTotal}
                  </span>
                </button>
              )}
              <button
                type="button"
                onMouseDown={(event) => event.stopPropagation()}
                onClick={toggleMaximized}
                className="flex h-7 w-7 items-center justify-center rounded-control bg-surface text-muted transition-colors hover:bg-subtle hover:text-primary"
                aria-label={maximized ? "还原Atlas面板" : "最大化Atlas面板"}
                title={maximized ? "还原对话窗口" : "最大化对话窗口"}
              >
                <svg
                  className="h-3.5 w-3.5"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  {maximized ? (
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth="2"
                      d="M9 4H4v5M15 20h5v-5M20 9V4h-5M4 15v5h5"
                    />
                  ) : (
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth="2"
                      d="M4 9V4h5M20 15v5h-5M15 4h5v5M9 20H4v-5"
                    />
                  )}
                </svg>
              </button>
              <button
                type="button"
                onMouseDown={(event) => event.stopPropagation()}
                onClick={closeDialog}
                className="flex h-7 w-7 items-center justify-center rounded-control bg-surface text-muted transition-colors hover:bg-subtle hover:text-primary"
                aria-label="关闭Atlas面板"
              >
                ✕
              </button>
            </div>

            {pendingTrayOpen && (
              <AtlasPendingTray
                items={pendingItems}
                total={pendingTotal}
                onClose={() => setPendingTrayOpen(false)}
                onOpen={openPendingAction}
              />
            )}

            <div
              ref={timelineRef}
              className="flex-1 space-y-3.5 overflow-y-auto p-4 pt-12 text-body"
            >
              {loadingMessages && messages.length === 0 && (
                <div className="text-caption text-muted">加载中…</div>
              )}
              {messages.map((message, index) => {
                if (message.kind === "ACTION" && message.action) {
                  return (
                    <div
                      key={`${message.message_id}-${index}`}
                      data-atlas-action-id={
                        message.action.action_id
                      }
                    >
                      <AtlasActionCard
                        action={message.action}
                        onExecute={executeAction}
                        disabled={streaming}
                      />
                    </div>
                  );
                }
                if (message.kind === "PROPOSAL_RESULT") {
                  const receipt = (message.metadata?.receipt ??
                    {}) as ProposalReceipt;
                  return (
                    <ProposalReceiptCard
                      key={`${message.message_id}-${index}`}
                      receipt={receipt}
                      onOpenCandidates={openCandidateCenter}
                    />
                  );
                }
                if (
                  message.kind === "SYSTEM_EVENT" ||
                  message.role === "system"
                ) {
                  return (
                    <SystemEventRow
                      key={`${message.message_id}-${index}`}
                      message={message}
                      onOpenCandidates={openCandidateCenter}
                    />
                  );
                }
                if (message.role === "user") {
                  return (
                    <div
                      key={`${message.message_id}-${index}`}
                      className="flex flex-col items-end gap-1"
                    >
                      <div
                        data-no-drag
                        className="max-w-xs cursor-text whitespace-pre-wrap rounded-panel rounded-tr-none bg-[var(--color-accent)] px-3.5 py-2 text-body leading-relaxed text-[var(--text-on-solid)]"
                      >
                        {message.content}
                      </div>
                      <CopyMessageButton text={message.content} />
                    </div>
                  );
                }
                return (
                  <div
                    key={`${message.message_id}-${index}`}
                    className="w-full space-y-1.5 leading-relaxed text-secondary"
                  >
                    {message.content ? (
                      <MarkdownMessage content={message.content} />
                    ) : streaming && index === messages.length - 1 ? (
                      <p className="text-muted">正在思考…</p>
                    ) : null}
                    {message.content && (
                      <CopyMessageButton text={message.content} />
                    )}
                  </div>
                );
              })}
              {toolStatus && (
                <div className="text-caption text-muted">{toolStatus}</div>
              )}
            </div>

            <div className="relative shrink-0 p-3">
              {effectiveContext && (
                <div className="mb-1.5 flex items-center gap-1.5 px-1.5 text-caption text-muted">
                  <span className="truncate">
                    当前领域：{effectiveContext.name}
                  </span>
                  <button
                    type="button"
                    onClick={() => setContextCleared(true)}
                    title="清除当前领域上下文"
                    aria-label="清除当前领域上下文"
                    className="flex h-4 w-4 shrink-0 items-center justify-center rounded-control text-muted transition-colors hover:bg-subtle hover:text-primary"
                  >
                    ×
                  </button>
                </div>
              )}
              <form
                onSubmit={handleSubmit}
                className={`flex gap-1.5 bg-subtle px-2 py-1.5 ${
                  inputMultiline
                    ? "flex-wrap items-center rounded-panel"
                    : "items-center rounded-pill"
                }`}
              >
                <button
                  type="button"
                  title="添加附件"
                  onClick={() =>
                    showToast("附件能力将在后续切片接入。", "info")
                  }
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-pill text-secondary transition-colors hover:bg-surface hover:text-primary"
                  aria-label="添加附件"
                >
                  <svg
                    className="h-4 w-4"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                    aria-hidden="true"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth="2"
                      d="M12 4v16m8-8H4"
                    />
                  </svg>
                </button>

                <textarea
                  ref={inputRef}
                  rows={1}
                  value={input}
                  onChange={(event) => setInput(event.target.value)}
                  onKeyDown={handleInputKeyDown}
                  aria-label="输入消息"
                  className={`min-w-0 resize-none cursor-text overflow-hidden bg-transparent px-1.5 py-1.5 text-body text-primary focus:shadow-none focus:outline-none focus-visible:shadow-none ${
                    inputMultiline
                      ? "order-first basis-full"
                      : "flex-1"
                  }`}
                />

                <div className={inputMultiline ? "ml-auto" : ""}>
                  <AtlasModelSelector
                    available={available}
                    selectedKey={selectedKey}
                    onSelect={setSelectedKey}
                    onOpenSettings={openSettings}
                  />
                </div>

                {input.trim() && (
                  <button
                    type="submit"
                    title={
                      streaming
                        ? "Atlas 正在回答"
                        : loadingMessages
                          ? "正在加载会话"
                          : "发送"
                    }
                    disabled={streaming || loadingMessages}
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-pill bg-[var(--color-accent-soft)] text-[var(--color-accent)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--text-on-solid)] disabled:cursor-not-allowed disabled:opacity-50"
                    aria-label="发送"
                  >
                    <svg
                      className="h-4 w-4"
                      fill="none"
                      stroke="currentColor"
                      viewBox="0 0 24 24"
                      aria-hidden="true"
                    >
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth="2.2"
                        d="M5 10l7-7m0 0l7 7m-7-7v18"
                      />
                    </svg>
                  </button>
                )}
              </form>
            </div>
          </div>

          {/* Resize handles: right / top / bottom / bottom-right corner. */}
          {!maximized && (
            <>
              <div
                className="absolute right-0 top-0 z-20 h-full w-1.5 cursor-ew-resize"
                data-no-drag
                aria-hidden="true"
                onMouseDown={(event) =>
                  startDialogResize(event, "right")
                }
              />
              <div
                className="absolute left-0 top-0 z-20 h-1.5 w-full cursor-ns-resize"
                data-no-drag
                aria-hidden="true"
                onMouseDown={(event) =>
                  startDialogResize(event, "top")
                }
              />
              <div
                className="absolute bottom-0 left-0 z-20 h-1.5 w-full cursor-ns-resize"
                data-no-drag
                aria-hidden="true"
                onMouseDown={(event) =>
                  startDialogResize(event, "bottom")
                }
              />
              <div
                className="atlas-resize-corner absolute bottom-0 right-0 z-20 h-4 w-4 cursor-nwse-resize"
                data-no-drag
                title="拖动调整尺寸 · 双击恢复默认"
                aria-hidden="true"
                onMouseDown={(event) =>
                  startDialogResize(event, "bottom-right")
                }
                onDoubleClick={resetDialogSize}
              />
            </>
          )}
        </section>
      )}

      {!(open && maximized) && (
        <div
          ref={ballContainerRef}
          className={`group fixed z-[9999] select-none ${
            ballPos ? "" : "bottom-8 right-8"
          }`}
          style={
            ballPos
              ? { left: ballPos.x, top: ballPos.y }
              : undefined
          }
        >
        <span
          className={`pointer-events-none absolute right-full top-1/2 z-[99999] mr-3 -translate-y-1/2 whitespace-nowrap rounded-control bg-[var(--tooltip-bg)] px-[10px] py-[5px] text-caption font-medium text-[var(--tooltip-text)] shadow-[var(--shadow-tooltip)] ${
            ballHintPinned ? "block" : "hidden group-hover:block"
          }`}
        >
          Atlas智能体 (双击开启对话 · 可拖动)
        </span>
        <button
          type="button"
          onDoubleClick={toggleDialog}
          onMouseDown={handleBallMouseDown}
          className="atlas-ball-pulse atlas-orb relative flex h-14 w-14 cursor-grab items-center justify-center rounded-pill shadow-2xl transition-transform hover:scale-105 active:cursor-grabbing active:scale-95"
          aria-label="Atlas智能体，双击开启对话，可拖动"
        >
          <span className="atlas-orb-sphere" aria-hidden="true">
            <span className="atlas-orb-gloss" />
          </span>
          <span className="atlas-orb-ring" aria-hidden="true" />
          <svg
            className="atlas-orb-mark relative transition-transform duration-300 group-hover:rotate-12"
            viewBox="0 0 32 32"
            fill="none"
            aria-hidden="true"
          >
            <defs>
              <linearGradient
                id="atlasOrbMarkLeg"
                x1="22"
                y1="9"
                x2="24"
                y2="27"
                gradientUnits="userSpaceOnUse"
              >
                <stop stopColor="var(--orb-mark-leg-1)" />
                <stop offset="1" stopColor="var(--orb-mark-leg-2)" />
              </linearGradient>
              <linearGradient
                id="atlasOrbMarkRibbon"
                x1="12"
                y1="25"
                x2="24"
                y2="16"
                gradientUnits="userSpaceOnUse"
              >
                <stop stopColor="var(--orb-mark-ribbon-1)" />
                <stop offset="0.55" stopColor="var(--orb-mark-ribbon-2)" />
                <stop offset="1" stopColor="var(--orb-mark-ribbon-3)" />
              </linearGradient>
            </defs>
            <path
              d="M16 4.5L5.5 27H10.3L18.2 9.3L16 4.5Z"
              fill="var(--orb-mark-base)"
            />
            <path
              d="M18.2 9.3L26.5 27H21.7L16 14.1L18.2 9.3Z"
              fill="url(#atlasOrbMarkLeg)"
            />
            <path
              d="M10.3 27L24.6 17.3L23.7 15.3L12.9 21.4L10.3 27Z"
              fill="url(#atlasOrbMarkRibbon)"
            />
          </svg>
          {pendingTotal > 0 && (
            <span className="pointer-events-none absolute -right-0.5 -top-0.5 flex h-5 min-w-5 items-center justify-center rounded-pill bg-[var(--status-danger)] px-1 text-caption font-semibold text-[var(--text-on-solid)] shadow">
              {pendingTotal > 9 ? "9+" : pendingTotal}
            </span>
          )}
        </button>
        </div>
      )}

      {open && pendingDeleteSession && (
        <div
          className="fixed inset-0 z-[9998] flex items-center justify-center bg-[var(--overlay-scrim)] p-4 backdrop-blur-sm"
          role="presentation"
          onClick={(event) => {
            if (
              event.target === event.currentTarget &&
              !deletingSession
            ) {
              setPendingDeleteSession(null);
            }
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="atlas-delete-session-title"
            aria-describedby="atlas-delete-session-desc"
            className="w-full max-w-sm rounded-panel bg-surface p-5 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <h2
              id="atlas-delete-session-title"
              className="text-title font-semibold text-primary"
            >
              删除会话
            </h2>
            <p
              id="atlas-delete-session-desc"
              className="mt-2 text-body leading-relaxed text-secondary"
            >
              确定删除会话“{pendingDeleteSession.title}”吗？聊天记录将无法恢复。
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                autoFocus
                disabled={deletingSession}
                onClick={() => setPendingDeleteSession(null)}
                className="rounded-control bg-subtle px-4 py-2 text-body font-medium text-secondary transition-colors hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
              >
                取消
              </button>
              <button
                type="button"
                disabled={deletingSession}
                onClick={confirmDeleteSession}
                className="rounded-control bg-[var(--status-danger)] px-4 py-2 text-body font-semibold text-[var(--text-on-solid)] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {deletingSession ? "删除中…" : "删除"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
