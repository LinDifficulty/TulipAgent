"use client";

/**
 * 消息通知全局状态 + 轮询（多个 NotificationBell 实例共享同一份数据）
 *
 * - 每 45 秒轮询一次未读数量和最新通知（页面可见时）；
 * - 发现新的未读通知时：弹出应用内 toast，并调用原生本地通知（Android / HarmonyOS）；
 * - 回到前台、网络恢复时立即刷新；
 * - 普通浏览器中不依赖原生能力，只显示应用内通知中心与 toast。
 */

import { useEffect, useSyncExternalStore } from "react";
import {
  clearReadNotifications,
  deleteNotification,
  getNotifications,
  getUnreadNotificationCount,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationData,
  type NotificationLink,
} from "./api";
import { showToast } from "./toast";
import { showLocalNotification } from "./native-bridge";

const POLL_INTERVAL_MS = 45 * 1000;
const POLL_LIST_LIMIT = 20;
const OPEN_LIST_LIMIT = 50;
const MAX_NATIVE_NOTIFICATIONS_PER_POLL = 3;

export interface NotificationState {
  items: NotificationData[];
  unreadCount: number;
  loading: boolean;
  initialized: boolean;
  error: string;
}

const INITIAL_STATE: NotificationState = {
  items: [],
  unreadCount: 0,
  loading: false,
  initialized: false,
  error: "",
};

let state: NotificationState = INITIAL_STATE;
const listeners = new Set<() => void>();

let pollTimer: number | null = null;
let consumerCount = 0;
let currentAccountId: number | null = null;
let lastMaxId: number | null = null;
let polling = false;
let started = false;

function setState(partial: Partial<NotificationState>) {
  state = { ...state, ...partial };
  listeners.forEach((listener) => {
    try {
      listener();
    } catch (error) {
      console.error("[notifications] listener error:", error);
    }
  });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function getSnapshot(): NotificationState {
  return state;
}

function getServerSnapshot(): NotificationState {
  return INITIAL_STATE;
}

function maxIdOf(items: NotificationData[]): number {
  return items.reduce((max, item) => (item.id > max ? item.id : max), 0);
}

function mergeItems(
  existing: NotificationData[],
  incoming: NotificationData[]
): NotificationData[] {
  const map = new Map<number, NotificationData>();
  for (const item of existing) map.set(item.id, item);
  for (const item of incoming) map.set(item.id, item);
  return Array.from(map.values()).sort((a, b) => {
    if (a.id !== b.id) return b.id - a.id;
    return b.created_at.localeCompare(a.created_at);
  });
}

/** 轮询一次：刷新列表与未读数，发现新通知时提醒用户 */
export async function refreshNotifications(options?: {
  silent?: boolean;
}): Promise<void> {
  if (polling) return;
  if (typeof navigator !== "undefined" && navigator.onLine === false) return;
  polling = true;
  if (!options?.silent && !state.initialized) {
    setState({ loading: true });
  }
  try {
    const [items, unreadCount] = await Promise.all([
      getNotifications({ limit: POLL_LIST_LIMIT }),
      getUnreadNotificationCount(),
    ]);

    const maxId = maxIdOf(items);
    if (lastMaxId === null) {
      // 首次拉取只建立基线，不提醒历史通知
      lastMaxId = maxId;
    } else if (maxId > lastMaxId) {
      const fresh = items
        .filter((item) => item.id > (lastMaxId as number) && !item.read)
        .sort((a, b) => a.id - b.id);
      lastMaxId = maxId;
      fresh.slice(0, MAX_NATIVE_NOTIFICATIONS_PER_POLL).forEach((item) => {
        const firstBodyLine = (item.body || "").split("\n")[0];
        const toastText = firstBodyLine
          ? `${item.title}：${firstBodyLine}`
          : item.title;
        showToast(toastText, "info", 4000);
        void showLocalNotification({
          id: item.id,
          title: item.title,
          body: item.body || "",
          link: item.link ? JSON.stringify(item.link) : undefined,
        });
      });
    }

    setState({
      items: mergeItems(state.items, items),
      unreadCount,
      loading: false,
      initialized: true,
      error: "",
    });
  } catch (error) {
    if (!options?.silent) {
      setState({
        loading: false,
        initialized: true,
        error: error instanceof Error ? error.message : "加载消息通知失败",
      });
    }
  } finally {
    polling = false;
  }
}

/** 打开通知中心时拉取更完整的列表 */
export async function loadNotificationList(): Promise<void> {
  setState({ loading: true, error: "" });
  try {
    const [items, unreadCount] = await Promise.all([
      getNotifications({ limit: OPEN_LIST_LIMIT }),
      getUnreadNotificationCount(),
    ]);
    const maxId = maxIdOf(items);
    if (lastMaxId === null) lastMaxId = maxId;
    setState({
      items: mergeItems(state.items, items),
      unreadCount,
      loading: false,
      initialized: true,
      error: "",
    });
  } catch (error) {
    setState({
      loading: false,
      error: error instanceof Error ? error.message : "加载消息通知失败",
    });
  }
}

export async function markNotificationReadById(id: number): Promise<void> {
  const target = state.items.find((item) => item.id === id);
  if (target && !target.read) {
    const now = new Date().toISOString();
    setState({
      items: state.items.map((item) =>
        item.id === id ? { ...item, read: true, read_at: now } : item
      ),
      unreadCount: Math.max(0, state.unreadCount - 1),
    });
  }
  try {
    await markNotificationRead(id);
  } catch {
    void refreshNotifications({ silent: true });
  }
}

export async function markAllNotificationsReadAll(): Promise<number> {
  const updated = await markAllNotificationsRead();
  const now = new Date().toISOString();
  setState({
    items: state.items.map((item) =>
      item.read ? item : { ...item, read: true, read_at: now }
    ),
    unreadCount: 0,
  });
  return updated;
}

export async function clearReadNotificationsAction(): Promise<number> {
  const deleted = await clearReadNotifications();
  setState({
    items: state.items.filter((item) => !item.read),
  });
  return deleted;
}

export async function deleteNotificationById(id: number): Promise<void> {
  const target = state.items.find((item) => item.id === id);
  await deleteNotification(id);
  setState({
    items: state.items.filter((item) => item.id !== id),
    unreadCount:
      target && !target.read
        ? Math.max(0, state.unreadCount - 1)
        : state.unreadCount,
  });
}

function resetStore() {
  lastMaxId = null;
  polling = false;
  setState({ ...INITIAL_STATE, items: [] });
}

function startTimer() {
  if (pollTimer !== null || typeof window === "undefined") return;
  pollTimer = window.setInterval(() => {
    if (document.visibilityState === "visible") {
      void refreshNotifications({ silent: true });
    }
  }, POLL_INTERVAL_MS);
}

function stopTimer() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer);
    pollTimer = null;
  }
}

function handleVisibilityOrFocus() {
  if (document.visibilityState === "visible") {
    void refreshNotifications({ silent: true });
  }
}

function handleOnline() {
  void refreshNotifications({ silent: true });
}

function installGlobalListeners() {
  if (started || typeof window === "undefined") return;
  started = true;
  document.addEventListener("visibilitychange", handleVisibilityOrFocus);
  window.addEventListener("focus", handleVisibilityOrFocus);
  window.addEventListener("online", handleOnline);
}

function removeGlobalListeners() {
  if (!started || typeof window === "undefined") return;
  started = false;
  document.removeEventListener("visibilitychange", handleVisibilityOrFocus);
  window.removeEventListener("focus", handleVisibilityOrFocus);
  window.removeEventListener("online", handleOnline);
}

/**
 * 订阅通知状态（每个 Bell 实例调用一次）。
 * 第一个实例挂载时开始轮询，最后一个卸载时停止；切换账号会清空状态。
 */
export function useNotifications(
  accountId: number | null | undefined,
  enabled: boolean
): NotificationState {
  useEffect(() => {
    if (!enabled || !accountId) {
      return;
    }
    if (currentAccountId !== accountId) {
      currentAccountId = accountId;
      resetStore();
    }
    consumerCount += 1;
    installGlobalListeners();
    startTimer();
    void refreshNotifications();
    return () => {
      consumerCount = Math.max(0, consumerCount - 1);
      if (consumerCount === 0) {
        stopTimer();
        removeGlobalListeners();
      }
    };
  }, [accountId, enabled]);

  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}

export function notificationKindIcon(kind: string): string {
  switch (kind) {
    case "event":
      return "📅";
    case "todo":
      return "✅";
    case "anniversary":
      return "🎉";
    case "task":
      return "📋";
    case "share":
      return "🤝";
    default:
      return "🔔";
  }
}

export type { NotificationData, NotificationLink };
