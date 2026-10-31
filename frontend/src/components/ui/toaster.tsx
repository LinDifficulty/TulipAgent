"use client";

import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Info } from "lucide-react";
import {
  dismissToast,
  getToasts,
  subscribeToasts,
  type ToastItem,
} from "@/lib/toast";

const TONE_STYLES: Record<ToastItem["tone"], string> = {
  success:
    "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/50 dark:bg-emerald-950/90 dark:text-emerald-300",
  error:
    "border-destructive/30 bg-destructive/10 text-destructive dark:bg-destructive/20",
  info: "border-border bg-background text-foreground",
};

/** 全局轻提示容器：挂在页面顶部，`showToast()` 触发后自动消失 */
export function Toaster() {
  const [toasts, setToasts] = useState<ToastItem[]>(getToasts);

  useEffect(() => subscribeToasts(setToasts), []);

  if (toasts.length === 0) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed inset-x-0 top-[calc(env(safe-area-inset-top)+1rem)] z-[100] flex flex-col items-center gap-2 px-4"
    >
      {toasts.map((toast) => {
        const Icon =
          toast.tone === "error"
            ? AlertCircle
            : toast.tone === "success"
              ? CheckCircle2
              : Info;
        return (
          <button
            key={toast.id}
            type="button"
            onClick={() => dismissToast(toast.id)}
            className={`pointer-events-auto flex max-w-[92vw] items-center gap-2 rounded-2xl border px-4 py-2.5 text-sm font-medium shadow-lg animate-fade-in-up ${TONE_STYLES[toast.tone]}`}
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="min-w-0 text-left leading-snug">
              {toast.message}
            </span>
          </button>
        );
      })}
    </div>
  );
}
