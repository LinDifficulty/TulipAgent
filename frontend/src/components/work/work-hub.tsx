"use client";

import { useEffect, useMemo, useState } from "react";
import { ArrowRight, LayoutGrid, Settings2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/contexts/auth-context";
import { ModuleSettingsDialog } from "./module-settings-dialog";
import {
  MODULE_BY_KEY,
  getDefaultModulePreferences,
  loadModulePreferences,
  saveModulePreferences,
  type ModulePreference,
  type WorkModuleKey,
} from "./work-modules";

interface WorkHubProps {
  onSelect: (view: WorkModuleKey) => void;
}

export function WorkHub({ onSelect }: WorkHubProps) {
  const { account } = useAuth();
  const accountId = account?.id ?? "guest";

  const [preferences, setPreferences] = useState<ModulePreference[]>(
    getDefaultModulePreferences
  );
  const [settingsOpen, setSettingsOpen] = useState(false);

  // 登录账号变化时加载该账号自己的模块偏好
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    setPreferences(loadModulePreferences(accountId));
  }, [accountId]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const visibleModules = useMemo(
    () =>
      preferences
        .filter((item) => item.visible)
        .map((item) => MODULE_BY_KEY[item.key]),
    [preferences]
  );

  const handleSavePreferences = (next: ModulePreference[]) => {
    setPreferences(next);
    saveModulePreferences(accountId, next);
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
            title="自定义模块"
            className="flex items-center gap-1.5 rounded-lg border border-border/60 bg-card px-3 py-2 text-sm font-medium text-muted-foreground transition-all duration-200 hover:bg-muted hover:text-foreground active:scale-95 shrink-0"
          >
            <Settings2 className="h-4 w-4" />
            自定义
          </button>
        </div>

        {/* Feature cards */}
        {visibleModules.length === 0 ? (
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
