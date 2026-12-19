"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertCircle, CheckCircle2, Download, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { showToast } from "@/lib/toast";
import type { AppUpdateInfo } from "@/lib/api";
import {
  checkForAppUpdate,
  downloadAndInstallAppUpdate,
  isNativeAndroid,
  openInstallPermissionSettings,
  type NativeAppInfo,
} from "@/lib/app-updater";

/** 用户在其他组件里手动触发检查更新时派发的事件名 */
export const CHECK_APP_UPDATE_EVENT = "tulip:check-app-update";

const AUTO_CHECK_DELAY_MS = 1200;
const RECHECK_INTERVAL_MS = 30 * 60 * 1000;

type Phase = "idle" | "prompt" | "downloading" | "permission" | "installing";

function formatSize(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return "";
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/**
 * Android 应用内更新入口（挂在根布局）：
 * - 启动后自动检查一次更新（仅 Android 原生壳生效）；
 * - 监听 CHECK_APP_UPDATE_EVENT 支持手动检查；
 * - 有新版本时展示更新说明，下载并调起系统安装器（原生 AppUpdater 插件）。
 */
export function AppUpdateGate() {
  const [open, setOpen] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [update, setUpdate] = useState<AppUpdateInfo | null>(null);
  const [current, setCurrent] = useState<NativeAppInfo | null>(null);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");

  const checkingRef = useRef(false);
  const busyRef = useRef(false);
  const lastCheckRef = useRef(0);

  useEffect(() => {
    busyRef.current = phase === "downloading" || phase === "installing";
  }, [phase]);

  const runCheck = useCallback(async (manual: boolean) => {
    if (checkingRef.current) {
      if (manual) showToast("正在检查更新，请稍候", "info");
      return;
    }
    if (!manual && busyRef.current) return;
    checkingRef.current = true;
    lastCheckRef.current = Date.now();
    try {
      const native = await isNativeAndroid();
      if (!native) {
        if (manual) {
          showToast("当前为网页版，刷新页面即可获取最新版本", "info");
        }
        return;
      }
      const result = await checkForAppUpdate();
      if (!result) {
        if (manual) {
          showToast("当前安装包不支持应用内更新，请手动安装新版 APK", "info", 4000);
        }
        return;
      }
      setCurrent(result.current);
      if (result.info.has_update) {
        setUpdate(result.info);
        setError("");
        setProgress(0);
        setPhase("prompt");
        setOpen(true);
      } else if (manual) {
        showToast(`已是最新版本（v${result.current.versionName}）`, "success");
      }
    } catch (err) {
      if (manual) {
        showToast(err instanceof Error ? err.message : "检查更新失败", "error");
      }
    } finally {
      checkingRef.current = false;
    }
  }, []);

  // 启动后自动检查一次
  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      if (!cancelled) void runCheck(false);
    }, AUTO_CHECK_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [runCheck]);

  // 手动检查入口（UserMenu「检查更新」）
  useEffect(() => {
    const onManualCheck = () => {
      void runCheck(true);
    };
    window.addEventListener(CHECK_APP_UPDATE_EVENT, onManualCheck);
    return () => window.removeEventListener(CHECK_APP_UPDATE_EVENT, onManualCheck);
  }, [runCheck]);

  // 从后台回到前台时，间隔超过 30 分钟则静默检查一次
  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - lastCheckRef.current < RECHECK_INTERVAL_MS) return;
      void runCheck(false);
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () =>
      document.removeEventListener("visibilitychange", onVisibilityChange);
  }, [runCheck]);

  const handleStartUpdate = async () => {
    if (!update) return;
    setError("");
    setProgress(0);
    setPhase("downloading");
    try {
      const result = await downloadAndInstallAppUpdate(update, (p) => {
        if (typeof p.percent === "number") {
          setProgress(Math.max(0, Math.min(100, Math.round(p.percent))));
        }
      });
      if (!result) {
        setError("当前安装包不支持应用内更新，请手动安装新版 APK");
        setPhase("prompt");
        return;
      }
      if (result.status === "permission_required") {
        setPhase("permission");
        return;
      }
      setPhase("installing");
      showToast("下载完成，请在系统安装界面确认更新", "success", 4000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "更新失败，请稍后重试");
      setPhase("prompt");
    }
  };

  const closable =
    phase !== "downloading" && (!update?.force || phase === "installing");

  const handleClose = () => {
    if (closable) {
      setOpen(false);
      setPhase("idle");
      setError("");
      setProgress(0);
    }
  };

  if (!open || !update || typeof document === "undefined") {
    return null;
  }

  const sizeText = formatSize(update.size);
  const newVersionLabel = update.version_name || String(update.version_code);

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={closable ? handleClose : undefined}
      />

      {/* Dialog card */}
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-xl w-[90vw] max-w-sm mx-4 max-h-[85vh] overflow-y-auto animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border sticky top-0 bg-background z-10">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10 dark:bg-primary/20">
              <Download className="h-4 w-4 text-primary" />
            </div>
            <h2 className="text-base font-semibold text-foreground">
              发现新版本 v{newVersionLabel}
            </h2>
          </div>
          {closable && (
            <button
              onClick={handleClose}
              className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Body */}
        <div className="px-5 py-4 space-y-3">
          <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>
              当前 v{current?.versionName ?? "?"} → 新版本 v{newVersionLabel}
            </span>
            {sizeText && <span className="shrink-0">{sizeText}</span>}
          </div>

          {update.changelog.length > 0 ? (
            <ul className="space-y-1.5 text-sm text-foreground leading-relaxed">
              {update.changelog.map((line, index) => (
                <li key={index} className="flex gap-2">
                  <span className="mt-2 h-1 w-1 rounded-full bg-primary shrink-0" />
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">
              本次更新包含若干改进与问题修复。
            </p>
          )}

          {update.force && phase === "prompt" && (
            <p className="text-xs text-amber-600 dark:text-amber-400">
              当前版本过旧，需要更新后才能继续使用。
            </p>
          )}

          {phase === "downloading" && (
            <div className="space-y-1.5">
              <div className="h-2 w-full rounded-full bg-muted overflow-hidden">
                <div
                  className="h-full bg-primary transition-[width] duration-150"
                  style={{ width: `${progress}%` }}
                />
              </div>
              <p className="text-xs text-muted-foreground text-right">
                正在下载 {progress}%
              </p>
            </div>
          )}

          {phase === "permission" && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 dark:border-amber-900/60 dark:bg-amber-950/30 px-3 py-2.5 text-xs leading-relaxed text-amber-700 dark:text-amber-300">
              首次更新需要允许 TulipAgent 安装应用。请在打开的系统设置里开启「允许安装未知应用」，然后返回点击「继续更新」。
            </div>
          )}

          {phase === "installing" && (
            <div className="flex items-center gap-2 text-sm text-emerald-600 dark:text-emerald-400">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              已打开系统安装界面，请按提示完成安装
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2 text-sm text-destructive">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex justify-end flex-wrap gap-2 px-5 py-3 border-t border-border sticky bottom-0 bg-background">
          {closable && phase !== "installing" && (
            <Button
              type="button"
              variant="ghost"
              onClick={handleClose}
            >
              稍后
            </Button>
          )}
          {phase === "permission" ? (
            <>
              <Button
                type="button"
                variant="outline"
                onClick={() => void openInstallPermissionSettings()}
              >
                去设置
              </Button>
              <Button type="button" onClick={() => void handleStartUpdate()}>
                继续更新
              </Button>
            </>
          ) : phase === "installing" ? (
            closable ? (
              <Button type="button" variant="ghost" onClick={handleClose}>
                关闭
              </Button>
            ) : null
          ) : (
            <Button
              type="button"
              onClick={() => void handleStartUpdate()}
              disabled={phase === "downloading"}
            >
              {phase === "downloading"
                ? `下载中 ${progress}%`
                : "立即更新"}
            </Button>
          )}
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
