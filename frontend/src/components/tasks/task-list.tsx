"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { createPortal } from "react-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Plus, Trash2, ClipboardList, Pencil, Archive, RotateCcw, ChevronDown, CheckCircle2, X } from "lucide-react";
import { getTasks, deleteTask, archiveTask, restoreTask, TaskData } from "@/lib/api";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { useAuth } from "@/contexts/auth-context";
import { TaskDialog } from "./task-dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ShareInfoSection } from "@/components/ui/share-info-section";

// ─── Priority border colors ──────────────────────────────────────────────────

const PRIORITY_BORDER: Record<string, string> = {
  high: "border-l-red-500 dark:border-l-red-400",
  medium: "border-l-amber-500 dark:border-l-amber-400",
  low: "border-l-emerald-500 dark:border-l-emerald-400",
};

const PRIORITY_LABEL: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};

const PRIORITY_DOT: Record<string, string> = {
  high: "bg-red-500",
  medium: "bg-amber-500",
  low: "bg-emerald-500",
};

// ─── Helpers ─────────────────────────────────────────────────────────────────

function formatMD(ts: number): string {
  const d = new Date(ts);
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}

function formatFull(ts: number): string {
  const d = new Date(ts);
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`;
}

function formatShort(ts: number): string {
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function daysAgo(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  const now = new Date();
  const diff = Math.floor((now.getTime() - d.getTime()) / 86400000);
  if (diff === 0) return "今天";
  if (diff === 1) return "昨天";
  if (diff < 7) return `${diff}天前`;
  return formatMD(d.getTime());
}

// ─── Component ───────────────────────────────────────────────────────────────

export function TaskList() {
  const { account } = useAuth();
  const isAdmin = account?.role === "admin";

  const [tasks, setTasks] = useState<TaskData[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editTask, setEditTask] = useState<TaskData | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [confirmDeleteArchivedId, setConfirmDeleteArchivedId] = useState<number | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [archivedTasks, setArchivedTasks] = useState<TaskData[]>([]);
  const [loadingArchived, setLoadingArchived] = useState(false);
  const [archivingIds, setArchivingIds] = useState<Set<number>>(new Set());
  const [detailTask, setDetailTask] = useState<TaskData | null>(null);

  const loadTasks = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getTasks({ archived: false });
      setTasks(data);
    } catch (error) {
      console.error("加载工作任务失败:", error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadTasks();
  }, [loadTasks]);

  useDataChangeListener("tasks", loadTasks);

  const handleCreated = (task: TaskData) => {
    setTasks((prev) => [task, ...prev]);
    emitDataChange("tasks");
  };

  const handleUpdated = (task: TaskData) => {
    setTasks((prev) => prev.map((t) => (t.id === task.id ? task : t)));
    emitDataChange("tasks");
  };

  const handleStartEdit = (task: TaskData) => {
    setEditTask(task);
    setDialogOpen(true);
  };

  const handleDelete = async (id: number) => {
    setConfirmDeleteId(id);
  };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setConfirmDeleteId(null);
    try {
      await deleteTask(id);
      setTasks((prev) => prev.filter((t) => t.id !== id));
      emitDataChange("tasks");
    } catch (error) {
      console.error("删除任务失败:", error);
    }
  };

  // ─── Archive handlers ────────────────────────────────────────────────────

  const handleArchive = async (id: number) => {
    if (archivingIds.has(id)) return;
    setArchivingIds((prev) => new Set(prev).add(id));
    try {
      await archiveTask(id);
      setTasks((prev) => prev.filter((t) => t.id !== id));
      // Refresh archived list if expanded
      if (showArchived) {
        loadArchivedTasks();
      }
      emitDataChange("tasks");
    } catch (error) {
      console.error("归档失败:", error);
    } finally {
      setArchivingIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }
  };

  const loadArchivedTasks = useCallback(async () => {
    try {
      setLoadingArchived(true);
      const data = await getTasks({ archived: true });
      setArchivedTasks(data);
    } catch (error) {
      console.error("加载归档失败:", error);
    } finally {
      setLoadingArchived(false);
    }
  }, []);

  const handleToggleArchived = useCallback(() => {
    const next = !showArchived;
    setShowArchived(next);
    if (next && archivedTasks.length === 0) {
      loadArchivedTasks();
    }
  }, [showArchived, archivedTasks.length, loadArchivedTasks]);

  const handleRestore = async (id: number) => {
    try {
      const restored = await restoreTask(id);
      setArchivedTasks((prev) => prev.filter((t) => t.id !== id));
      setTasks((prev) => [...prev, restored]);
      emitDataChange("tasks");
    } catch (error) {
      console.error("恢复失败:", error);
    }
  };

  const handleDeleteArchived = async (id: number) => {
    setConfirmDeleteArchivedId(id);
  };

  const handleConfirmDeleteArchived = async () => {
    const id = confirmDeleteArchivedId;
    if (id === null) return;
    setConfirmDeleteArchivedId(null);
    try {
      await deleteTask(id);
      setArchivedTasks((prev) => prev.filter((t) => t.id !== id));
      emitDataChange("tasks");
    } catch (error) {
      console.error("删除失败:", error);
    }
  };

  // Sort: in-progress first (by start_date desc), then completed (by start_date desc)
  const sortedTasks = useMemo(() => {
    const inProgress = tasks.filter((t) => t.progress < 100);
    const completed = tasks.filter((t) => t.progress >= 100);
    const sortFn = (a: TaskData, b: TaskData) => b.start_date.localeCompare(a.start_date);
    return [...inProgress.sort(sortFn), ...completed.sort(sortFn)];
  }, [tasks]);

  return (
    <div className="space-y-4">
      {/* ===== Unified task card ===== */}
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-100 dark:bg-blue-900/30">
              <ClipboardList className="h-4 w-4 text-blue-500" />
            </div>
            工作任务
            {tasks.length > 0 && (
              <span className="text-xs font-normal text-muted-foreground ml-1">
                ({tasks.filter((t) => t.progress < 100).length}/{tasks.length})
              </span>
            )}
          </CardTitle>
          <Button
            size="sm"
            onClick={() => { setEditTask(null); setDialogOpen(true); }}
            className="h-8 rounded-lg text-xs font-medium gap-1"
          >
            <Plus className="h-3.5 w-3.5" />
            添加
          </Button>
        </CardHeader>

        <CardContent>
          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-20 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : sortedTasks.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <ClipboardList className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">暂无工作任务</p>
              <p className="text-muted-foreground/60 text-xs mt-1">点击上方按钮创建新任务</p>
            </div>
          ) : (
            <>
              {/* ===== DESKTOP layout ===== */}
              <div className="hidden md:block space-y-1.5">
                {sortedTasks.map((task, idx) => {
                  const isCompleted = task.progress >= 100;
                  const borderCls = PRIORITY_BORDER[task.priority] || PRIORITY_BORDER.medium;
                  const dotCls = PRIORITY_DOT[task.priority] || PRIORITY_DOT.medium;
                  const startTs = new Date(task.start_date + "T00:00:00").getTime();
                  const endTs = task.end_date
                    ? new Date(task.end_date + "T00:00:00").getTime()
                    : Date.now();
                  const durationDays = Math.max(1, Math.round((Math.max(endTs, startTs + 86400000) - startTs) / 86400000) + 1);

                  return (
                    <div
                      key={task.id}
                      className={`border border-border/50 rounded-lg overflow-hidden animate-fade-in-up group cursor-pointer
                        border-l-4 ${borderCls}
                        ${isCompleted ? "opacity-65" : ""}`}
                      style={{ animationDelay: `${idx * 50}ms` }}
                      onClick={() => setDetailTask(task)}
                    >
                      <div className="flex items-center gap-3 px-3.5 py-2.5">
                        {/* Priority dot */}
                        <div className={`w-2 h-2 rounded-full shrink-0 ${dotCls}`} />

                        {/* Content */}
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <p
                              className={`text-sm leading-snug truncate ${
                                isCompleted
                                  ? "text-muted-foreground line-through"
                                  : "text-foreground font-medium"
                              }`}
                            >
                              {task.content}
                            </p>
                            <span className="text-[10px] text-muted-foreground shrink-0">
                              {PRIORITY_LABEL[task.priority]}
                            </span>
                          </div>

                          {/* Date row + progress bar */}
                          <div className="flex items-center gap-2 mt-1">
                            <span className="text-xs text-muted-foreground shrink-0 tabular-nums">
                              {formatShort(new Date(task.start_date + "T00:00:00").getTime())}
                            </span>

                            {/* Simple progress bar: 0→100%, always starts from left */}
                            <div className="flex-1 h-1.5 rounded-full bg-muted overflow-hidden">
                              <div
                                className="h-full rounded-full bg-primary transition-all duration-500"
                                style={{ width: `${task.progress}%` }}
                              />
                            </div>

                            <span className="text-xs text-muted-foreground shrink-0 tabular-nums">
                              {task.end_date
                                ? formatShort(new Date(task.end_date + "T00:00:00").getTime())
                                : "至今"}
                            </span>

                            {/* Relative time for ongoing tasks */}
                            {!task.end_date && !isCompleted && (
                              <span className="text-[10px] text-muted-foreground/50 shrink-0">
                                ({daysAgo(task.start_date)} 起)
                              </span>
                            )}
                          </div>

                          {/* Full date info — matches mobile layout */}
                          <div className="flex items-center gap-3 mt-1.5 text-xs text-muted-foreground">
                            <span className="text-muted-foreground/50 w-7 shrink-0">开始</span>
                            <span className="text-foreground font-medium">
                              {formatFull(startTs)}
                            </span>
                            <span className="text-muted-foreground/50 w-7 shrink-0">结束</span>
                            <span className="text-foreground font-medium">
                              {task.end_date
                                ? formatFull(new Date(task.end_date + "T00:00:00").getTime())
                                : "至今"}
                            </span>
                            <span className="text-muted-foreground/50 w-7 shrink-0">持续</span>
                            <span>{durationDays} 天</span>
                          </div>
                        </div>

                        {/* Progress % */}
                        <span className="text-xs font-semibold text-foreground tabular-nums w-9 text-right shrink-0">
                          {task.progress}%
                        </span>

                        {/* Actions */}
                        <div className="flex items-center gap-0.5 shrink-0 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                          {isCompleted && (task.created_by === String(account?.id) || isAdmin) && (
                            <Button
                              variant="ghost"
                              size="icon"
                              className="h-7 w-7 hover:bg-emerald-100 hover:text-emerald-600 dark:hover:bg-emerald-900/30 dark:hover:text-emerald-400"
                              onClick={(e) => { e.stopPropagation(); handleArchive(task.id); }}
                              disabled={archivingIds.has(task.id)}
                              title="归档"
                            >
                              <Archive className="h-3 w-3" />
                            </Button>
                          )}
                          {(task.created_by === String(account?.id) || isAdmin) && (
                            <>
                              <Button
                                variant="ghost"
                                size="icon"
                                className="h-7 w-7 hover:bg-primary/10 hover:text-primary"
                                onClick={(e) => { e.stopPropagation(); handleStartEdit(task); }}
                              >
                                <Pencil className="h-3 w-3" />
                              </Button>
                              <Button
                                variant="ghost"
                                size="icon"
                                className="h-7 w-7 hover:bg-destructive/10 hover:text-destructive"
                                onClick={(e) => { e.stopPropagation(); handleDelete(task.id); }}
                              >
                                <Trash2 className="h-3 w-3" />
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* ===== MOBILE layout ===== */}
              <div className="md:hidden space-y-2.5">
                {sortedTasks.map((task, idx) => {
                  const isCompleted = task.progress >= 100;
                  const borderCls = PRIORITY_BORDER[task.priority] || PRIORITY_BORDER.medium;
                  const dotCls = PRIORITY_DOT[task.priority] || PRIORITY_DOT.medium;

                  // Compute duration days inline
                  const startTs = new Date(task.start_date + "T00:00:00").getTime();
                  const endTs = task.end_date
                    ? new Date(task.end_date + "T00:00:00").getTime()
                    : Date.now();
                  const durationDays = Math.max(1, Math.round((Math.max(endTs, startTs + 86400000) - startTs) / 86400000) + 1);

                  return (
                    <div
                      key={task.id}
                      className={`border border-border/50 rounded-lg overflow-hidden animate-fade-in-up cursor-pointer
                        border-l-4 ${borderCls}
                        ${isCompleted ? "opacity-65" : ""}`}
                      style={{ animationDelay: `${idx * 50}ms` }}
                      onClick={() => setDetailTask(task)}
                    >
                      <div className="p-3">
                        {/* Header: dot + content + progress */}
                        <div className="flex items-center gap-2 mb-2">
                          <div className={`w-2 h-2 rounded-full shrink-0 ${dotCls}`} />
                          <span
                            className={`text-sm leading-snug flex-1 min-w-0 ${
                              isCompleted
                                ? "text-muted-foreground line-through"
                                : "text-foreground font-medium"
                            }`}
                          >
                            {task.content}
                          </span>
                          <span className="text-xs font-semibold text-foreground tabular-nums shrink-0">
                            {task.progress}%
                          </span>
                        </div>

                        {/* Full date display */}
                        <div className="flex flex-col gap-0.5 mb-2.5 text-xs text-muted-foreground ml-4">
                          <div className="flex items-center gap-1.5">
                            <span className="text-muted-foreground/50 w-8 shrink-0">开始</span>
                            <span className="text-foreground font-medium">
                              {formatFull(new Date(task.start_date + "T00:00:00").getTime())}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-muted-foreground/50 w-8 shrink-0">结束</span>
                            <span className="text-foreground font-medium">
                              {task.end_date
                                ? formatFull(new Date(task.end_date + "T00:00:00").getTime())
                                : "至今"}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-muted-foreground/50 w-8 shrink-0">持续</span>
                            <span>{durationDays} 天</span>
                          </div>
                        </div>

                        {/* Simple progress bar: 0→100% */}
                        <div className="h-2 rounded-full bg-muted overflow-hidden mb-2.5 ml-4">
                          <div
                            className="h-full rounded-full bg-primary transition-all duration-500"
                            style={{ width: `${task.progress}%` }}
                          />
                        </div>

                        {/* Bottom row: date compact + priority + actions */}
                        <div className="flex items-center justify-between ml-4">
                          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                            <span>{formatShort(new Date(task.start_date + "T00:00:00").getTime())}</span>
                            <span className="text-muted-foreground/30">→</span>
                            <span>
                              {task.end_date
                                ? formatShort(new Date(task.end_date + "T00:00:00").getTime())
                                : "至今"}
                            </span>
                            <span className="text-[10px] text-muted-foreground/40 ml-1">
                              {PRIORITY_LABEL[task.priority]}优先级
                            </span>
                          </div>

                          <div className="flex items-center gap-0.5">
                              {isCompleted && (task.created_by === String(account?.id) || isAdmin) && (
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="h-7 w-7 hover:bg-emerald-100 hover:text-emerald-600 dark:hover:bg-emerald-900/30 dark:hover:text-emerald-400"
                                  onClick={(e) => { e.stopPropagation(); handleArchive(task.id); }}
                                  disabled={archivingIds.has(task.id)}
                                  title="归档"
                                >
                                  <Archive className="h-3 w-3" />
                                </Button>
                              )}
                              {(task.created_by === String(account?.id) || isAdmin) && (
                                <>
                                  <Button
                                    variant="ghost"
                                    size="icon"
                                    className="h-7 w-7 hover:bg-primary/10 hover:text-primary"
                                    onClick={(e) => { e.stopPropagation(); handleStartEdit(task); }}
                                  >
                                    <Pencil className="h-3 w-3" />
                                  </Button>
                                  <Button
                                    variant="ghost"
                                    size="icon"
                                    className="h-7 w-7 hover:bg-destructive/10 hover:text-destructive"
                                    onClick={(e) => { e.stopPropagation(); handleDelete(task.id); }}
                                  >
                                    <Trash2 className="h-3 w-3" />
                                  </Button>
                                </>
                              )}
                            </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}

          {/* ===== Archive section ===== */}
          {sortedTasks.length > 0 && (
            <div className="mt-3 pt-3 border-t border-border/30">
              <button
                onClick={handleToggleArchived}
                className="flex items-center gap-2 w-full text-xs text-muted-foreground hover:text-foreground transition-colors duration-200 py-1.5 px-1 rounded-md hover:bg-muted/40"
              >
                <Archive className="h-3.5 w-3.5" />
                <span>已归档任务</span>
                <ChevronDown
                  className={`h-3.5 w-3.5 ml-auto transition-transform duration-200 ${
                    showArchived ? "rotate-180" : ""
                  }`}
                />
              </button>

              {showArchived && (
                <div className="mt-2 space-y-1.5">
                  {loadingArchived ? (
                    <div className="space-y-2">
                      {[1, 2].map((i) => (
                        <div key={i} className="h-10 rounded-lg shimmer bg-muted/30" />
                      ))}
                    </div>
                  ) : archivedTasks.length === 0 ? (
                    <p className="text-center text-muted-foreground/60 text-xs py-4">
                      暂无归档任务
                    </p>
                  ) : (
                    archivedTasks.map((task, i) => {
                      const borderCls = PRIORITY_BORDER[task.priority] || PRIORITY_BORDER.medium;
                      return (
                        <div
                          key={task.id}
                          className="group flex items-center gap-3 p-3 rounded-lg border border-border/30 bg-muted/20 animate-fade-in-up"
                          style={{ animationDelay: `${i * 40}ms` }}
                        >
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500/60" />
                          <div className="flex-1 min-w-0">
                            <p className="text-[13px] text-muted-foreground line-through truncate">
                              {task.content}
                            </p>
                            <div className="flex items-center gap-2 mt-1">
                              <span className={`w-1.5 h-1.5 rounded-full ${
                                PRIORITY_DOT[task.priority] || PRIORITY_DOT.medium
                              }`} />
                              <span className="text-[10px] text-muted-foreground">
                                {PRIORITY_LABEL[task.priority]}优先级
                              </span>
                              {task.updated_at && (
                                <span className="text-[10px] text-muted-foreground/50">
                                  归档于 {task.updated_at.slice(0, 10)}
                                </span>
                              )}
                            </div>
                          </div>
                          {(task.created_by === String(account?.id) || isAdmin) && (
                            <>
                              <Button
                                variant="ghost"
                                size="icon"
                                className="shrink-0 h-7 w-7 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-primary/10 hover:text-primary"
                                onClick={() => handleRestore(task.id)}
                                title="恢复"
                              >
                                <RotateCcw className="h-3.5 w-3.5" />
                              </Button>
                              <Button
                                variant="ghost"
                                size="icon"
                                className="shrink-0 h-7 w-7 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                                onClick={() => handleDeleteArchived(task.id)}
                                title="删除"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Dialogs */}
      <TaskDialog
        open={dialogOpen}
        onClose={() => { setDialogOpen(false); setEditTask(null); }}
        onCreated={handleCreated}
        onUpdated={handleUpdated}
        editTask={editTask}
      />

      <ConfirmDialog
        open={confirmDeleteId !== null}
        onClose={() => setConfirmDeleteId(null)}
        onConfirm={handleConfirmDelete}
        variant="danger"
        title="删除工作任务"
        message="确定删除这条工作任务吗？此操作不可撤销。"
      />

      <ConfirmDialog
        open={confirmDeleteArchivedId !== null}
        onClose={() => setConfirmDeleteArchivedId(null)}
        onConfirm={handleConfirmDeleteArchived}
        variant="danger"
        title="删除已归档任务"
        message="确定删除这条已归档的工作任务吗？"
      />

      {/* 工作任务详情预览 */}
      {detailTask && (() => {
        const startTs = new Date(detailTask.start_date + "T00:00:00").getTime();
        const endTs = detailTask.end_date
          ? new Date(detailTask.end_date + "T00:00:00").getTime()
          : Date.now();
        const durationDays = Math.max(1, Math.round((Math.max(endTs, startTs + 86400000) - startTs) / 86400000) + 1);
        const isCompleted = detailTask.progress >= 100;
        return createPortal(
          <div className="fixed inset-0 z-50 flex items-center justify-center">
            <div
              className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
              onClick={() => setDetailTask(null)}
            />
            <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up">
              <div className="flex items-center justify-between px-5 py-4 border-b border-border">
                <div className="flex items-center gap-2.5">
                  <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-100 dark:bg-blue-900/30">
                    <ClipboardList className="h-4 w-4 text-blue-500" />
                  </div>
                  <h2 className="text-base font-semibold text-foreground">任务详情</h2>
                </div>
                <button
                  onClick={() => setDetailTask(null)}
                  className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="p-5 space-y-4">
                {/* 任务内容 */}
                <div>
                  <p className={`text-sm font-semibold leading-relaxed ${isCompleted ? "text-muted-foreground line-through" : "text-foreground"}`}>
                    {detailTask.content}
                  </p>
                </div>

                {/* 进度条 */}
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs text-muted-foreground">进度</span>
                    <span className="text-xs font-semibold text-foreground">{detailTask.progress}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-muted overflow-hidden">
                    <div
                      className="h-full rounded-full bg-primary transition-all duration-500"
                      style={{ width: `${detailTask.progress}%` }}
                    />
                  </div>
                </div>

                {/* 基本信息 */}
                <div className="space-y-2 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">开始</span>
                    <span className="text-foreground font-medium">{formatFull(startTs)}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">结束</span>
                    <span className="text-foreground font-medium">
                      {detailTask.end_date ? formatFull(endTs) : "至今"}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">持续</span>
                    <span className="text-foreground font-medium">{durationDays} 天</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">优先级</span>
                    <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                      detailTask.priority === "high"
                        ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300"
                        : detailTask.priority === "low"
                        ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300"
                        : "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                    }`}>
                      {PRIORITY_LABEL[detailTask.priority]}优先级
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">状态</span>
                    {isCompleted ? (
                      <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                        已完成
                      </span>
                    ) : (
                      <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                        进行中
                      </span>
                    )}
                  </div>
                </div>

                {/* 共享信息 */}
                <ShareInfoSection
                  scope={detailTask.scope}
                  sharedWith={detailTask.shared_with}
                  createdBy={detailTask.created_by}
                  createdAt={detailTask.created_at}
                  updatedAt={detailTask.updated_at || undefined}
                />
              </div>
              <div className="flex justify-end px-5 py-3 border-t border-border">
                <Button variant="ghost" onClick={() => setDetailTask(null)}>关闭</Button>
              </div>
            </div>
          </div>,
          document.body
        );
      })()}
    </div>
  );
}
