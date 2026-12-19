"use client";

import { useCallback, useState } from "react";
import { createPortal } from "react-dom";
import { Bell, CheckCheck, Trash2, X } from "lucide-react";
import { useAuth } from "@/contexts/auth-context";
import { showToast } from "@/lib/toast";
import { requestNativeNotificationPermission } from "@/lib/native-bridge";
import {
  clearReadNotificationsAction,
  deleteNotificationById,
  loadNotificationList,
  markAllNotificationsReadAll,
  markNotificationReadById,
  notificationKindIcon,
  useNotifications,
  type NotificationData,
  type NotificationLink,
} from "@/lib/notification-store";

interface NotificationBellProps {
  onNavigate?: (link: NotificationLink | null | undefined) => void;
  className?: string;
}

let permissionRequested = false;

function formatTime(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const sameDay =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate();
  const pad = (n: number) => String(n).padStart(2, "0");
  if (sameDay) {
    return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
  const sameYear = date.getFullYear() === now.getFullYear();
  const dayLabel = `${date.getMonth() + 1}月${date.getDate()}日`;
  return sameYear
    ? `${dayLabel} ${pad(date.getHours())}:${pad(date.getMinutes())}`
    : `${date.getFullYear()}年${dayLabel}`;
}

/**
 * 消息通知铃铛 + 通知中心弹窗。
 * 挂在桌面端侧边栏底部和移动端顶部栏；状态由 lib/notification-store 全局共享，
 * 多个实例不会重复轮询或重复弹系统通知。
 */
export function NotificationBell({ onNavigate, className }: NotificationBellProps) {
  const { account, isAuthenticated } = useAuth();
  const { items, unreadCount, loading, error } = useNotifications(
    account?.id ?? null,
    isAuthenticated
  );
  const [open, setOpen] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);

  const handleOpen = useCallback(() => {
    setOpen(true);
    void loadNotificationList();
    if (!permissionRequested) {
      permissionRequested = true;
      void requestNativeNotificationPermission();
    }
  }, []);

  const handleClose = () => setOpen(false);

  const handleItemClick = (item: NotificationData) => {
    if (!item.read) {
      void markNotificationReadById(item.id);
    }
    setOpen(false);
    onNavigate?.(item.link ?? null);
  };

  const handleMarkAll = async () => {
    if (actionBusy || unreadCount === 0) return;
    setActionBusy(true);
    try {
      await markAllNotificationsReadAll();
      showToast("已全部标记为已读");
    } catch (err) {
      showToast(err instanceof Error && err.message ? err.message : "操作失败", "error");
    } finally {
      setActionBusy(false);
    }
  };

  const handleClearRead = async () => {
    if (actionBusy || !items.some((item) => item.read)) return;
    setActionBusy(true);
    try {
      const deleted = await clearReadNotificationsAction();
      showToast(deleted > 0 ? `已清空 ${deleted} 条已读通知` : "没有可清空的已读通知");
    } catch (err) {
      showToast(err instanceof Error && err.message ? err.message : "操作失败", "error");
    } finally {
      setActionBusy(false);
    }
  };

  const handleDelete = async (
    event: React.MouseEvent,
    item: NotificationData
  ) => {
    event.stopPropagation();
    try {
      await deleteNotificationById(item.id);
    } catch (err) {
      showToast(err instanceof Error && err.message ? err.message : "删除失败", "error");
    }
  };

  const hasRead = items.some((item) => item.read);

  const panel =
    open && typeof document !== "undefined"
      ? createPortal(
          <div className="fixed inset-0 z-50 flex items-center justify-center">
            <div
              className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
              onClick={handleClose}
            />
            <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-md mx-4 max-h-[82vh] flex flex-col animate-fade-in-up">
              {/* 头部 */}
              <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10 dark:bg-primary/20">
                    <Bell className="h-4 w-4 text-primary" />
                  </div>
                  <div>
                    <h2 className="text-base font-semibold text-foreground">
                      消息通知
                    </h2>
                    <p className="text-[11px] text-muted-foreground">
                      {unreadCount > 0
                        ? `${unreadCount} 条未读`
                        : "没有未读消息"}
                    </p>
                  </div>
                </div>
                <button
                  onClick={handleClose}
                  className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {/* 工具栏 */}
              <div className="flex items-center justify-between gap-2 px-5 py-2 border-b border-border/60 shrink-0">
                <button
                  onClick={() => void handleMarkAll()}
                  disabled={actionBusy || unreadCount === 0}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium text-primary hover:bg-primary/10 transition-colors disabled:opacity-40 disabled:pointer-events-none"
                >
                  <CheckCheck className="h-3.5 w-3.5" />
                  全部已读
                </button>
                <button
                  onClick={() => void handleClearRead()}
                  disabled={actionBusy || !hasRead}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:opacity-40 disabled:pointer-events-none"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  清空已读
                </button>
              </div>

              {/* 列表 */}
              <div className="flex-1 overflow-y-auto p-3 space-y-1.5">
                {loading && items.length === 0 ? (
                  <div className="space-y-2 p-1">
                    {[1, 2, 3].map((i) => (
                      <div key={i} className="h-16 rounded-lg shimmer bg-muted/30" />
                    ))}
                  </div>
                ) : error && items.length === 0 ? (
                  <div className="text-center py-10">
                    <p className="text-sm text-destructive">{error}</p>
                    <button
                      onClick={() => void loadNotificationList()}
                      className="mt-2 text-xs font-medium text-primary hover:underline"
                    >
                      重新加载
                    </button>
                  </div>
                ) : items.length === 0 ? (
                  <div className="text-center py-12">
                    <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                      <Bell className="h-7 w-7 text-muted-foreground/25" />
                    </div>
                    <p className="text-sm text-muted-foreground">暂时没有消息通知</p>
                    <p className="text-xs text-muted-foreground/60 mt-1">
                      日程提醒、待办到期、纪念日、工作任务和共享提醒会出现在这里
                    </p>
                  </div>
                ) : (
                  items.map((item) => (
                    <div
                      key={item.id}
                      className={`group relative flex items-start gap-3 p-3 rounded-lg border transition-all duration-200 cursor-pointer ${
                        item.read
                          ? "border-transparent bg-transparent hover:bg-muted/40"
                          : "border-primary/15 bg-primary/[0.04] dark:bg-primary/[0.08] hover:bg-primary/[0.08]"
                      }`}
                      onClick={() => handleItemClick(item)}
                    >
                      <div className="shrink-0 w-8 h-8 rounded-lg bg-muted/60 flex items-center justify-center text-base">
                        {notificationKindIcon(item.kind)}
                      </div>
                      <div className="flex-1 min-w-0 pr-6">
                        <div className="flex items-center gap-1.5">
                          {!item.read && (
                            <span className="shrink-0 h-1.5 w-1.5 rounded-full bg-primary" />
                          )}
                          <p
                            className={`text-[13px] truncate text-render-optimized ${
                              item.read
                                ? "font-normal text-muted-foreground"
                                : "font-semibold text-foreground"
                            }`}
                          >
                            {item.title}
                          </p>
                        </div>
                        {item.body && (
                          <p className="text-xs text-muted-foreground mt-0.5 line-clamp-2 whitespace-pre-wrap break-words">
                            {item.body}
                          </p>
                        )}
                        <p className="text-[10px] text-muted-foreground/60 mt-1">
                          {formatTime(item.created_at)}
                        </p>
                      </div>
                      <button
                        onClick={(event) => void handleDelete(event, item)}
                        aria-label="删除通知"
                        className="absolute right-2 top-2 h-7 w-7 rounded-lg flex items-center justify-center text-muted-foreground/50 hover:text-destructive hover:bg-destructive/10 transition-colors opacity-100 md:opacity-0 md:group-hover:opacity-100"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>,
          document.body
        )
      : null;

  return (
    <>
      <button
        onClick={handleOpen}
        className={`relative p-1.5 rounded-lg transition-all text-muted-foreground hover:text-primary hover:bg-primary/10 ${
          className || ""
        }`}
        title="消息通知"
        aria-label={
          unreadCount > 0 ? `消息通知（${unreadCount} 条未读）` : "消息通知"
        }
      >
        <Bell className="h-4 w-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-destructive text-white text-[9px] font-semibold leading-4 text-center shadow-sm">
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>
      {panel}
    </>
  );
}
