"use client";

import { useState, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Gift, Trash2, Plus, Pencil, X } from "lucide-react";
import { getAnniversaries, deleteAnniversary, AnniversaryData } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { formatDate } from "@/lib/utils";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { daysUntilAnniversary, toLunarDateString, getRepeatLabel, getCalendarTypeLabel } from "@/lib/lunar-utils";
import { AnniversaryDialog } from "./anniversary-dialog";
import { AnniversaryEditDialog } from "./anniversary-edit-dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ShareInfoSection } from "@/components/ui/share-info-section";

/** 按「下次发生」排序：即将到来的在前，已过的不重复纪念日排最后。 */
function sortAnniversaries(list: AnniversaryData[]): AnniversaryData[] {
  const now = new Date();
  return list
    .map((item) => ({
      item,
      countdown: daysUntilAnniversary(
        item.date,
        item.calendar_type,
        item.repeat_rule,
        now
      ),
    }))
    .sort((a, b) => {
      const aPast = a.countdown.days < 0;
      const bPast = b.countdown.days < 0;
      if (aPast !== bPast) return aPast ? 1 : -1;
      if (a.countdown.days !== b.countdown.days) {
        return a.countdown.days - b.countdown.days;
      }
      return a.item.date.localeCompare(b.item.date);
    })
    .map(({ item }) => item);
}

export function AnniversaryList() {
  const { account, isAdmin } = useAuth();
  const [anniversaries, setAnniversaries] = useState<AnniversaryData[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editDialogOpen, setEditDialogOpen] = useState(false);
  const [editingAnniversary, setEditingAnniversary] = useState<AnniversaryData | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [detailAnniversary, setDetailAnniversary] = useState<AnniversaryData | null>(null);

  const loadAnniversaries = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getAnniversaries();
      setAnniversaries(sortAnniversaries(data));
    } catch (error) {
      console.error("加载纪念日失败:", error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAnniversaries();
  }, [loadAnniversaries]);

  // 监听其他组件实例的数据变更
  useDataChangeListener("anniversaries", loadAnniversaries);

  // 跨过午夜后重新渲染，避免倒计时停留在昨天
  const [, setDayTick] = useState(0);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const schedule = () => {
      const now = new Date();
      const nextMidnight = new Date(
        now.getFullYear(),
        now.getMonth(),
        now.getDate() + 1
      );
      timer = setTimeout(() => {
        setDayTick((tick) => tick + 1);
        schedule();
      }, nextMidnight.getTime() - now.getTime() + 1000);
    };
    schedule();
    // 手机 WebView 切回前台时也刷新一次，避免后台定时器被节流后倒计时停留在旧日期
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        setDayTick((tick) => tick + 1);
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, []);

  const handleDelete = async (id: number) => {
    setConfirmDeleteId(id);
  };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setConfirmDeleteId(null);
    try {
      await deleteAnniversary(id);
      setAnniversaries((prev) => prev.filter((a) => a.id !== id));
      emitDataChange("anniversaries");
    } catch (error) {
      console.error("删除失败:", error);
    }
  };

  const handleCreated = (anniversary: AnniversaryData) => {
    setAnniversaries((prev) => sortAnniversaries([...prev, anniversary]));
    emitDataChange("anniversaries");
  };

  const handleEdit = (anniversary: AnniversaryData) => {
    setEditingAnniversary(anniversary);
    setEditDialogOpen(true);
  };

  const handleUpdated = (updated: AnniversaryData) => {
    setAnniversaries((prev) =>
      sortAnniversaries(prev.map((a) => (a.id === updated.id ? updated : a)))
    );
    emitDataChange("anniversaries");
  };

  const detailCountdown = detailAnniversary
    ? daysUntilAnniversary(
        detailAnniversary.date,
        detailAnniversary.calendar_type,
        detailAnniversary.repeat_rule
      )
    : null;

  return (
    <>
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold text-render-optimized">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-rose-100 dark:bg-rose-900/30">
              <Gift className="h-4 w-4 text-rose-500" />
            </div>
            纪念日
          </CardTitle>
          <Button
            size="sm"
            onClick={() => setDialogOpen(true)}
            className="h-8 rounded-lg text-xs font-medium px-3 gap-1"
          >
            <Plus className="h-3.5 w-3.5" />
            添加
          </Button>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-16 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : anniversaries.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <Gift className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">
                暂无纪念日
              </p>
              <p className="text-muted-foreground/60 text-xs mt-1">
                点击添加记录重要日子
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              {anniversaries.map((item, i) => {
                const countdown = daysUntilAnniversary(item.date, item.calendar_type, item.repeat_rule);
                const { days, label } = countdown;
                const isLunar = item.calendar_type === "lunar";
                const displayDate = isLunar ? toLunarDateString(item.date) : formatDate(item.date);
                return (
                  <div
                    key={item.id}
                    className="group relative flex items-start justify-between p-3.5 rounded-lg border border-border/50 bg-background hover:bg-muted/40 transition-all duration-200 animate-fade-in-up cursor-pointer"
                    style={{ animationDelay: `${i * 60}ms` }}
                    onClick={() => setDetailAnniversary(item)}
                  >
                    <div className="flex-1 min-w-0">
                      <h4 className="font-semibold text-[13px] truncate text-foreground text-render-optimized">
                        {item.title}
                      </h4>
                      <p className="text-[11px] text-muted-foreground mt-1 tabular-nums">
                        {displayDate}
                        {item.repeat_rule && item.repeat_rule !== "none" && (
                          <span className="ml-2 text-rose-400">{getRepeatLabel(item.repeat_rule)}</span>
                        )}
                        {isLunar && (
                          <span className="ml-1 text-amber-500">农历</span>
                        )}
                        <span
                          className={`inline-flex items-center ml-2 text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${
                            item.scope === "personal"
                              ? "bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-600"
                              : (item.shared_with && item.shared_with.length > 0)
                              ? "bg-emerald-100 text-emerald-600 border-emerald-300 dark:bg-emerald-900/30 dark:text-emerald-400 dark:border-emerald-700"
                              : "bg-blue-100 text-blue-600 border-blue-300 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700"
                          }`}
                        >
                          {item.scope === "personal" ? "个人" : (item.shared_with && item.shared_with.length > 0) ? "指定共享" : "组内共享"}
                        </span>
                      </p>
                      <p className={`text-[12px] mt-1.5 font-medium ${days === 0 ? "text-rose-500" : days > 0 && days <= 7 ? "text-amber-500" : "text-muted-foreground"}`}>
                        {label}
                        {item.repeat_rule !== "none" && countdown.nextDate !== item.date && (
                          <span className="ml-1.5 font-normal text-muted-foreground/60">
                            · 下次 {countdown.nextDate}
                            {isLunar && countdown.lunarLabel
                              ? `（农历${countdown.lunarLabel}${
                                  countdown.leapFallback ? "，该年无闰月" : ""
                                }）`
                              : ""}
                          </span>
                        )}
                      </p>
                    </div>
                    {(item.created_by === String(account?.id) || isAdmin) && (
                      <div className="flex items-center gap-1 shrink-0 opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200">
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-8 w-8 rounded-lg hover:bg-muted"
                          onClick={(e) => { e.stopPropagation(); handleEdit(item); }}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-8 w-8 rounded-lg hover:bg-destructive/10 hover:text-destructive"
                          onClick={(e) => { e.stopPropagation(); item.id && handleDelete(item.id); }}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <AnniversaryDialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        onCreated={handleCreated}
      />
      <AnniversaryEditDialog
        open={editDialogOpen}
        onClose={() => setEditDialogOpen(false)}
        onUpdated={handleUpdated}
        anniversary={editingAnniversary}
      />

      <ConfirmDialog
        open={confirmDeleteId !== null}
        onClose={() => setConfirmDeleteId(null)}
        onConfirm={handleConfirmDelete}
        variant="danger"
        title="删除纪念日"
        message="确定删除这个纪念日吗？"
      />

      {/* 纪念日详情预览 */}
      {detailAnniversary && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div
            className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
            onClick={() => setDetailAnniversary(null)}
          />
          <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up">
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-rose-100 dark:bg-rose-900/30">
                  <Gift className="h-4 w-4 text-rose-500" />
                </div>
                <h2 className="text-base font-semibold text-foreground">纪念日详情</h2>
              </div>
              <button
                onClick={() => setDetailAnniversary(null)}
                className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-4">
              {/* 标题 */}
              <div>
                <p className="text-sm font-semibold text-foreground">{detailAnniversary.title}</p>
              </div>

              {/* 描述 */}
              {detailAnniversary.description && (
                <div className="pt-1">
                  <p className="text-[11px] text-muted-foreground/60 mb-1">描述</p>
                  <p className="text-sm text-foreground/80 leading-relaxed whitespace-pre-wrap">
                    {detailAnniversary.description}
                  </p>
                </div>
              )}

              {/* 基本信息 */}
              <div className="space-y-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground/60 w-14 shrink-0">日期</span>
                  <span className="text-foreground font-medium">
                    {detailAnniversary.calendar_type === "lunar"
                      ? `农历${toLunarDateString(detailAnniversary.date)}`
                      : formatDate(detailAnniversary.date)}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground/60 w-14 shrink-0">倒计时</span>
                  <span className={`font-medium ${detailCountdown?.days === 0 ? "text-rose-500" : detailCountdown && detailCountdown.days > 0 && detailCountdown.days <= 7 ? "text-amber-500" : detailCountdown && detailCountdown.days < 0 ? "text-muted-foreground" : "text-foreground"}`}>
                    {detailCountdown?.label}
                  </span>
                </div>
                {detailAnniversary.repeat_rule !== "none" && detailCountdown && (
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">下次</span>
                    <span className="text-foreground font-medium">
                      {detailCountdown.nextDate}
                      {detailAnniversary.calendar_type === "lunar" && detailCountdown.lunarLabel
                        ? `（农历${detailCountdown.lunarLabel}）`
                        : ""}
                      {detailCountdown.leapFallback && (
                        <span className="ml-1 text-[10px] text-amber-500">该年无闰月</span>
                      )}
                    </span>
                  </div>
                )}
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground/60 w-14 shrink-0">重复</span>
                  <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                    detailAnniversary.repeat_rule === "yearly"
                      ? "bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300"
                      : detailAnniversary.repeat_rule === "monthly"
                      ? "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                      : "bg-slate-100 text-slate-600 dark:bg-slate-800/40 dark:text-slate-400"
                  }`}>
                    {getRepeatLabel(detailAnniversary.repeat_rule || "yearly") + "提醒"}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground/60 w-14 shrink-0">日历</span>
                  <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                    detailAnniversary.calendar_type === "lunar"
                      ? "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                      : "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300"
                  }`}>
                    {getCalendarTypeLabel(detailAnniversary.calendar_type || "solar")}
                  </span>
                </div>
              </div>

              {/* 共享信息 */}
              <ShareInfoSection
                scope={detailAnniversary.scope}
                sharedWith={detailAnniversary.shared_with}
                createdBy={detailAnniversary.created_by}
              />
            </div>
            <div className="flex justify-end px-5 py-3 border-t border-border">
              <Button variant="ghost" onClick={() => setDetailAnniversary(null)}>关闭</Button>
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
}

