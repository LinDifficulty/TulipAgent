"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, LayoutGrid, Loader2, Settings2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/contexts/auth-context";
import { getWorkbenchPreferences, saveWorkbenchPreferences } from "@/lib/api";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { showToast } from "@/lib/toast";
import { ModuleSettingsDialog } from "./module-settings-dialog";
import {
  MODULE_BY_KEY,
  getDefaultModulePreferences,
  loadCachedModulePreferences,
  normalizeModulePreferences,
  saveCachedModulePreferences,
  type ModulePreference,
  type WorkModuleKey,
} from "./work-modules";

interface WorkHubProps {
  onSelect: (view: WorkModuleKey) => void;
}

export function WorkHub({ onSelect }: WorkHubProps) {
  const { account } = useAuth();
  const accountId = account?.id ?? null;

  const [preferences, setPreferences] = useState<ModulePreference[]>(
    getDefaultModulePreferences
  );
  // loading: 首次加载中；ready: 可展示模块列表；error: 无本地缓存且加载失败
  const [status, setStatus] = useState<"loading" | "ready" | "error">(
    "loading"
  );
  // 与数据库同步完成后才允许打开自定义弹窗，避免用默认/旧缓存覆盖数据库里的配置
  const [synced, setSynced] = useState(false);
  // 加载失败：无缓存时显示整页错误态；有缓存时保留缓存展示并提示同步失败
  const [syncError, setSyncError] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const preferencesRef = useRef(preferences);
  const saveSeqRef = useRef(0);

  // 保持 ref 指向最新偏好（并发保存/同步竞态时用作基准）
  useEffect(() => {
    preferencesRef.current = preferences;
  }, [preferences]);

  // 账号变化或点击重试时：先用本地缓存即时渲染，再以数据库为准同步（必要时迁移旧缓存）
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    let active = true;

    if (accountId === null) {
      const defaults = getDefaultModulePreferences();
      preferencesRef.current = defaults;
      setPreferences(defaults);
      setStatus("ready");
      setSynced(true);
      return () => {
        active = false;
      };
    }

    const cached = loadCachedModulePreferences(accountId);
    if (cached) {
      preferencesRef.current = cached;
      setPreferences(cached);
      setStatus("ready");
    } else {
      const defaults = getDefaultModulePreferences();
      preferencesRef.current = defaults;
      setPreferences(defaults);
      setStatus("loading");
    }
    setSynced(false);
    setSyncError(false);

    const seqBefore = saveSeqRef.current;

    void (async () => {
      let failedWithoutCache = false;
      let syncFailed = false;
      try {
        const remote = await getWorkbenchPreferences();
        if (!active || saveSeqRef.current !== seqBefore) return;

        if (remote === null) {
          // 数据库还没有记录：一次性把旧版只存在 localStorage 的偏好迁移上去
          if (cached) {
            try {
              await saveWorkbenchPreferences(cached);
            } catch {
              // 迁移失败静默忽略，下次加载时重试
            }
          }
        } else {
          const normalized = normalizeModulePreferences(remote);
          preferencesRef.current = normalized;
          setPreferences(normalized);
          saveCachedModulePreferences(accountId, normalized);
        }
      } catch {
        // 同步失败时一律不允许编辑（synced 保持 false）：
        // 有缓存则保留缓存展示并提示重试；无缓存则显示整页错误态，
        // 避免用未同步的旧配置覆盖数据库里的最新配置
        syncFailed = true;
        if (active) setSyncError(true);
        if (!cached) {
          failedWithoutCache = true;
          if (active) setStatus("error");
        }
      } finally {
        if (active) {
          if (!failedWithoutCache) setStatus("ready");
          if (!syncFailed) setSynced(true);
        }
      }
    })();

    return () => {
      active = false;
    };
  }, [accountId, reloadTick]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 桌面端/移动端各挂载一个 WorkHub，保存后通过事件同步另一份实例
  const handleExternalChange = useCallback(() => {
    if (accountId === null) return;
    const cached = loadCachedModulePreferences(accountId);
    if (cached) {
      // 其他实例刚保存过：忽略本实例仍在途的旧请求，并更新回写基准
      saveSeqRef.current += 1;
      preferencesRef.current = cached;
      setPreferences(cached);
      setStatus("ready");
      setSynced(true);
      setSyncError(false);
    }
  }, [accountId]);

  useDataChangeListener("workbench", handleExternalChange);

  const visibleModules = useMemo(
    () =>
      preferences
        .filter((item) => item.visible)
        .map((item) => MODULE_BY_KEY[item.key]),
    [preferences]
  );

  const handleSavePreferences = async (
    next: ModulePreference[]
  ): Promise<boolean> => {
    if (accountId === null) return false;

    const previous = preferencesRef.current;
    saveSeqRef.current += 1;
    // 立即记录用户的最新配置，避免仍在途的同步/迁移请求用旧值回写
    preferencesRef.current = next;
    try {
      const saved = await saveWorkbenchPreferences(next);
      const normalized = normalizeModulePreferences(
        saved.length > 0 ? saved : next
      );
      preferencesRef.current = normalized;
      setPreferences(normalized);
      saveCachedModulePreferences(accountId, normalized);
      emitDataChange("workbench");
      return true;
    } catch (error) {
      preferencesRef.current = previous;
      showToast(
        error instanceof Error && error.message
          ? error.message
          : "保存工作台设置失败，请稍后重试",
        "error"
      );
      return false;
    }
  };

  return (
    <div className="h-full overflow-y-auto p-4 md:p-8 scroll-container">
      <div className="max-w-lg mx-auto">
        {/* Header */}
        <div className="mb-8 animate-fade-in-up flex items-start justify-between gap-3">
          <div>
            <h2 className="text-2xl font-bold text-foreground text-render-optimized tracking-tight">
              工作台
            </h2>
            <p className="text-sm text-muted-foreground mt-1.5 font-normal">
              管理你们的日程和待办
            </p>
          </div>
          <button
            onClick={() => setSettingsOpen(true)}
            disabled={!synced}
            title="自定义模块"
            className="flex items-center gap-1.5 rounded-lg border border-border/60 bg-card px-3 py-2 text-sm font-medium text-muted-foreground transition-all duration-200 hover:bg-muted hover:text-foreground active:scale-95 shrink-0 disabled:pointer-events-none disabled:opacity-50"
          >
            <Settings2 className="h-4 w-4" />
            自定义
          </button>
        </div>

        {/* 有本地缓存但数据库同步失败：保留列表展示，提示重试 */}
        {status === "ready" && syncError && (
          <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-border bg-muted/50 px-3.5 py-2.5 text-sm text-muted-foreground animate-fade-in">
            <span className="min-w-0">
              工作台设置同步失败，当前显示的是本机缓存
            </span>
            <button
              type="button"
              onClick={() => setReloadTick((tick) => tick + 1)}
              className="shrink-0 rounded-lg px-2.5 py-1 text-sm font-medium text-primary transition-colors hover:bg-primary/10"
            >
              重试
            </button>
          </div>
        )}

        {/* Feature cards */}
        {status === "loading" ? (
          <div className="flex items-center justify-center py-16 animate-fade-in-up">
            <Loader2 className="h-6 w-6 animate-spin text-primary" />
          </div>
        ) : status === "error" ? (
          <div className="flex flex-col items-center justify-center py-16 text-center animate-fade-in-up">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-muted mb-4">
              <LayoutGrid className="h-6 w-6 text-muted-foreground/60" />
            </div>
            <p className="text-sm font-medium text-foreground">
              工作台设置加载失败
            </p>
            <p className="text-sm text-muted-foreground mt-1">
              请检查网络后重试
            </p>
            <Button
              type="button"
              variant="outline"
              className="mt-4"
              onClick={() => setReloadTick((tick) => tick + 1)}
            >
              重试
            </Button>
          </div>
        ) : visibleModules.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-center animate-fade-in-up">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-muted mb-4">
              <LayoutGrid className="h-6 w-6 text-muted-foreground/60" />
            </div>
            <p className="text-sm font-medium text-foreground">
              所有模块都已隐藏
            </p>
            <p className="text-sm text-muted-foreground mt-1">
              点击自定义按钮，选择需要显示的模块
            </p>
            <Button
              type="button"
              variant="outline"
              className="mt-4"
              disabled={!synced}
              onClick={() => setSettingsOpen(true)}
            >
              自定义模块
            </Button>
          </div>
        ) : (
          <div className="space-y-4">
            {visibleModules.map(
              ({ key, label, description, icon: Icon, color, bg }, i) => (
                <Card
                  key={key}
                  className={`group cursor-pointer transition-all duration-200 hover:shadow-md active:scale-[0.99] animate-fade-in-up overflow-hidden`}
                  style={{ animationDelay: `${(i + 1) * 100}ms` }}
                  onClick={() => onSelect(key)}
                >
                  <CardContent className="flex items-center gap-4 p-5 md:p-6 relative">
                    <div
                      className={`flex items-center justify-center w-14 h-14 rounded-2xl ${bg} shrink-0 transition-transform duration-200 group-hover:scale-105`}
                    >
                      <Icon className={`h-6 w-6 ${color}`} />
                    </div>
                    <div className="flex-1 min-w-0 relative">
                      <h3 className="font-bold text-[15px] text-foreground text-render-optimized">
                        {label}
                      </h3>
                      <p className="text-sm text-muted-foreground mt-1 font-normal leading-relaxed">
                        {description}
                      </p>
                    </div>
                    <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-muted shrink-0 transition-all duration-200 group-hover:bg-muted/80">
                      <ArrowRight className="h-4 w-4 text-muted-foreground/40 transition-colors duration-200 group-hover:text-foreground/60" />
                    </div>
                  </CardContent>
                </Card>
              )
            )}
          </div>
        )}
      </div>

      {/* 自定义模块弹窗 */}
      <ModuleSettingsDialog
        open={settingsOpen}
        preferences={preferences}
        onClose={() => setSettingsOpen(false)}
        onSave={handleSavePreferences}
      />
    </div>
  );
}
