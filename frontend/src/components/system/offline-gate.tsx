"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Bell,
  Calendar,
  ClipboardList,
  CloudOff,
  Gift,
  ListTodo,
  RefreshCw,
  ShoppingCart,
  Sparkles,
  Utensils,
  WifiOff,
  X,
  Brain,
} from "lucide-react";
import { useAuth } from "@/contexts/auth-context";
import { API_BASE } from "@/lib/api-base";
import { getOfflineSnapshot, type OfflineSnapshot } from "@/lib/api";
import {
  CachedOfflineSnapshot,
  loadOfflineSnapshotCache,
  OFFLINE_SNAPSHOT_UPDATED_EVENT,
  OPEN_OFFLINE_SNAPSHOT_EVENT,
  saveOfflineSnapshotCache,
} from "@/lib/offline-cache";
import {
  clearNativeAuth,
  saveNativeOfflineSnapshot,
  syncNativeAuth,
} from "@/lib/native-bridge";

const REFRESH_INTERVAL_MS = 5 * 60 * 1000;

function formatSavedAt(ts: number): string {
  try {
    return new Date(ts).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

function formatPrice(price?: number | null): string {
  if (price === null || price === undefined) return "";
  return `¥${Number(price).toLocaleString("zh-CN", {
    maximumFractionDigits: 2,
  })}`;
}

interface SnapshotSection {
  key: string;
  label: string;
  icon: typeof Calendar;
  color: string;
  lines: string[];
}

function buildSections(snapshot: OfflineSnapshot): SnapshotSection[] {
  return [
    {
      key: "events",
      label: "近期日程",
      icon: Calendar,
      color: "text-violet-600 dark:text-violet-400",
      lines: snapshot.events.map((e) =>
        e.all_day ? `全天 · ${e.title}` : `${e.start_time} · ${e.title}`
      ),
    },
    {
      key: "todos",
      label: "未完成待办",
      icon: ListTodo,
      color: "text-purple-600 dark:text-purple-400",
      lines: snapshot.todos.map(
        (t) => t.title + (t.due_date ? ` · 截止 ${t.due_date}` : "")
      ),
    },
    {
      key: "anniversaries",
      label: "纪念日",
      icon: Gift,
      color: "text-rose-600 dark:text-rose-400",
      lines: snapshot.anniversaries.map((a) => `${a.title} · ${a.countdown_label}`),
    },
    {
      key: "tasks",
      label: "进行中的工作任务",
      icon: ClipboardList,
      color: "text-blue-600 dark:text-blue-400",
      lines: snapshot.tasks.map(
        (t) =>
          `${t.content}` +
          ` · 进度 ${t.progress}%` +
          (t.end_date ? ` · 截止 ${t.end_date}` : "")
      ),
    },
    {
      key: "shopping",
      label: "购物清单（未购买）",
      icon: ShoppingCart,
      color: "text-emerald-600 dark:text-emerald-400",
      lines: snapshot.shopping.map((s) => s.name),
    },
    {
      key: "wishes",
      label: "愿望清单",
      icon: Sparkles,
      color: "text-pink-600 dark:text-pink-400",
      lines: snapshot.wishes.map(
        (w) =>
          `${w.title}` +
          (formatPrice(w.price) ? ` · ${formatPrice(w.price)}` : "") +
          ` · ${w.status}`
      ),
    },
    {
      key: "dishes",
      label: "家庭小馆可点菜品",
      icon: Utensils,
      color: "text-orange-600 dark:text-orange-400",
      lines: snapshot.dishes.map((d) => d.name),
    },
    {
      key: "notifications",
      label: "未读通知",
      icon: Bell,
      color: "text-amber-600 dark:text-amber-400",
      lines: snapshot.notifications.map(
        (n) => `${n.title}` + (n.body ? ` — ${n.body.split("\n")[0]}` : "")
      ),
    },
    {
      key: "memories",
      label: "长期记忆",
      icon: Brain,
      color: "text-indigo-600 dark:text-indigo-400",
      lines: snapshot.memories.map((m) => m.content),
    },
  ];
}

/**
 * 离线 & 原生同步入口（挂在根布局，位于 AuthProvider 内）：
 * - 在线且有登录态时，每 5 分钟 / 回到前台 / 网络恢复时刷新只读离线快照，
 *   写入 localStorage 并同步到原生壳（Android 兜底页 / HarmonyOS 后台任务）；
 * - 把登录令牌同步给原生壳，用于后台轮询通知与推送；
 * - 断网时显示离线提示条，可打开只读的离线快照面板。
 */
export function OfflineGate() {
  const { account, token, isAuthenticated } = useAuth();
  const [online, setOnline] = useState(true);
  const [entry, setEntry] = useState<CachedOfflineSnapshot | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState("");
  const refreshingRef = useRef(false);
  const wasAuthenticatedRef = useRef(false);

  // 初始在线状态 & 本地缓存
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (typeof navigator !== "undefined" && typeof navigator.onLine === "boolean") {
      setOnline(navigator.onLine);
    }
    setEntry(loadOfflineSnapshotCache());
  }, []);
  /* eslint-enable react-hooks/set-state-in-effect */

  const refreshSnapshot = useCallback(async () => {
    if (!isAuthenticated || !token) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) return;
    if (refreshingRef.current) return;
    refreshingRef.current = true;
    setRefreshing(true);
    setRefreshError("");
    try {
      const snapshot = await getOfflineSnapshot();
      const saved = saveOfflineSnapshotCache(snapshot, account?.id ?? null);
      setEntry(saved);
      await saveNativeOfflineSnapshot(JSON.stringify(snapshot));
      window.dispatchEvent(new Event(OFFLINE_SNAPSHOT_UPDATED_EVENT));
    } catch (error) {
      console.warn("[offline] 同步离线快照失败:", error);
      setRefreshError("同步失败，稍后会自动重试");
    } finally {
      refreshingRef.current = false;
      setRefreshing(false);
    }
  }, [account, isAuthenticated, token]);

  // 同步登录态到原生壳（登录时配置后台通知轮询 / 退出时清理）
  useEffect(() => {
    if (isAuthenticated && token) {
      wasAuthenticatedRef.current = true;
      const apiBase =
        API_BASE || (typeof window !== "undefined" ? window.location.origin : "");
      // 优先用 localStorage 里的最新令牌（用户可能在头像菜单里改过令牌）
      const activeToken =
        (typeof window !== "undefined" ? localStorage.getItem("tulip_token") : null) ||
        token;
      void syncNativeAuth(apiBase, activeToken);
    } else if (!isAuthenticated && wasAuthenticatedRef.current) {
      wasAuthenticatedRef.current = false;
      void clearNativeAuth();
    }
  }, [isAuthenticated, token]);

  // 登录 / 切号后刷新快照，并每 5 分钟静默刷新一次
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!isAuthenticated) return;
    void refreshSnapshot();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void refreshSnapshot();
      }
    }, REFRESH_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [isAuthenticated, account?.id, refreshSnapshot]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 在线状态监听
  useEffect(() => {
    const handleOnline = () => {
      setOnline(true);
      void refreshSnapshot();
    };
    const handleOffline = () => setOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [refreshSnapshot]);

  // 回到前台时刷新快照
  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible" && isAuthenticated) {
        void refreshSnapshot();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => document.removeEventListener("visibilitychange", onVisibilityChange);
  }, [isAuthenticated, refreshSnapshot]);

  // 打开离线快照面板（UserMenu 按钮触发）
  useEffect(() => {
    const onOpen = () => {
      setEntry(loadOfflineSnapshotCache());
      setPanelOpen(true);
    };
    window.addEventListener(OPEN_OFFLINE_SNAPSHOT_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_OFFLINE_SNAPSHOT_EVENT, onOpen);
  }, []);

  if (!isAuthenticated) return null;

  // 缓存必须属于当前账号，避免切换账号后展示上一个账号的数据
  const currentEntry =
    entry && (entry.accountId === null || entry.accountId === undefined || entry.accountId === account?.id)
      ? entry
      : null;
  const snapshot = currentEntry?.snapshot || null;
  const sections = snapshot ? buildSections(snapshot) : [];

  const banner = !online ? (
    <div className="fixed top-2 left-1/2 -translate-x-1/2 z-[60] animate-fade-in">
      <button
        onClick={() => {
          setEntry(loadOfflineSnapshotCache());
          setPanelOpen(true);
        }}
        className="inline-flex items-center gap-2 px-3.5 py-2 rounded-full bg-amber-500 text-white text-xs font-medium shadow-lg hover:bg-amber-600 active:scale-95 transition-all"
      >
        <WifiOff className="h-3.5 w-3.5" />
        当前离线 · 查看离线快照
      </button>
    </div>
  ) : null;

  const panel =
    panelOpen && typeof document !== "undefined"
      ? createPortal(
          <div className="fixed inset-0 z-50 flex items-center justify-center">
            <div
              className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
              onClick={() => setPanelOpen(false)}
            />
            <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-lg mx-4 max-h-[85vh] flex flex-col animate-fade-in-up">
              <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900/40">
                    <CloudOff className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                  </div>
                  <div>
                    <h2 className="text-base font-semibold text-foreground">
                      离线快照
                    </h2>
                    <p className="text-[11px] text-muted-foreground">
                      {currentEntry
                        ? `只读缓存 · 更新于 ${formatSavedAt(currentEntry.savedAt)}`
                        : "只读缓存"}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setPanelOpen(false)}
                  className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-5 space-y-4">
                {!snapshot ? (
                  <div className="text-center py-10">
                    <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                      <CloudOff className="h-7 w-7 text-muted-foreground/30" />
                    </div>
                    <p className="text-sm text-muted-foreground">
                      还没有离线缓存
                    </p>
                    <p className="text-xs text-muted-foreground/60 mt-1">
                      连接网络打开应用后会自动同步一份只读快照
                    </p>
                  </div>
                ) : (
                  <>
                    <p className="text-[11px] text-muted-foreground/70 leading-relaxed">
                      离线时只能查看这份缓存数据，添加、修改、共享等操作需要联网后使用。
                    </p>
                    {sections.map((section) => {
                      const Icon = section.icon;
                      return (
                        <div key={section.key}>
                          <div className="flex items-center gap-2 mb-1.5">
                            <Icon className={`h-3.5 w-3.5 ${section.color}`} />
                            <span className="text-xs font-semibold text-foreground">
                              {section.label}
                            </span>
                            <span className="text-[10px] text-muted-foreground/60">
                              {section.lines.length}
                            </span>
                          </div>
                          {section.lines.length === 0 ? (
                            <p className="text-[11px] text-muted-foreground/50 pl-5">
                              暂无
                            </p>
                          ) : (
                            <ul className="space-y-1 pl-5">
                              {section.lines.slice(0, 8).map((line, idx) => (
                                <li
                                  key={idx}
                                  className="text-xs text-foreground/80 leading-relaxed break-words"
                                >
                                  · {line}
                                </li>
                              ))}
                              {section.lines.length > 8 && (
                                <li className="text-[10px] text-muted-foreground/50">
                                  … 还有 {section.lines.length - 8} 条
                                </li>
                              )}
                            </ul>
                          )}
                        </div>
                      );
                    })}
                  </>
                )}
              </div>

              <div className="flex items-center justify-between gap-2 px-5 py-3 border-t border-border shrink-0">
                <span className="text-[10px] text-muted-foreground/60 truncate">
                  {refreshError || (online ? "在线，可手动刷新缓存" : "离线中，联网后自动更新")}
                </span>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => void refreshSnapshot()}
                    disabled={refreshing || !online}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-border bg-card text-foreground hover:bg-muted transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
                    />
                    刷新
                  </button>
                  <button
                    onClick={() => setPanelOpen(false)}
                    className="px-3 py-1.5 rounded-lg text-xs font-medium bg-primary text-primary-foreground hover:opacity-90 transition-all"
                  >
                    关闭
                  </button>
                </div>
              </div>
            </div>
          </div>,
          document.body
        )
      : null;

  return (
    <>
      {banner}
      {panel}
    </>
  );
}
