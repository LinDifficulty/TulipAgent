"use client";

import { useState, useEffect, useCallback } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Plus, Trash2, ClipboardList, Pencil } from "lucide-react";
import { getTasks, deleteTask, TaskData } from "@/lib/api";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { useAuth } from "@/contexts/auth-context";
import { TaskDialog } from "./task-dialog";
import { TaskChart } from "./task-chart";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const PRIORITY_CONFIG: Record<string, { label: string; color: string; bg: string; bar: string }> = {
  high: { label: "高", color: "text-red-600 dark:text-red-400", bg: "bg-red-100 dark:bg-red-900/40", bar: "bg-red-500" },
  medium: { label: "中", color: "text-amber-600 dark:text-amber-400", bg: "bg-amber-100 dark:bg-amber-900/40", bar: "bg-amber-500" },
  low: { label: "低", color: "text-emerald-600 dark:text-emerald-400", bg: "bg-emerald-100 dark:bg-emerald-900/40", bar: "bg-emerald-500" },
};

function formatDate(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}

function daysAgo(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  const now = new Date();
  const diff = Math.floor((now.getTime() - d.getTime()) / 86400000);
  if (diff === 0) return "今天";
  if (diff === 1) return "昨天";
  if (diff < 7) return `${diff}天前`;
  return formatDate(dateStr);
}

export function TaskList() {
  const { account } = useAuth();
  const isAdmin = account?.role === "admin";

  const [tasks, setTasks] = useState<TaskData[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editTask, setEditTask] = useState<TaskData | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  const loadTasks = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getTasks();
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

  const inProgress = tasks.filter((t) => t.progress < 100);
  const completed = tasks.filter((t) => t.progress >= 100);

  return (
    <div className="space-y-4">
      {/* Chart: task timeline */}
      <TaskChart tasks={tasks} loading={loading} />

      {/* In-progress tasks */}
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-100 dark:bg-blue-900/30">
              <ClipboardList className="h-4 w-4 text-blue-500" />
            </div>
            进行中
            {inProgress.length > 0 && (
              <span className="text-xs font-normal text-muted-foreground ml-1">
                ({inProgress.length})
              </span>
            )}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Button
            size="sm"
            onClick={() => { setEditTask(null); setDialogOpen(true); }}
            className="h-9 w-full rounded-lg text-xs font-medium mb-4 gap-1"
          >
            <Plus className="h-3.5 w-3.5" />
            添加工作任务
          </Button>

          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-20 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : inProgress.length === 0 && completed.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <ClipboardList className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">暂无工作任务</p>
              <p className="text-muted-foreground/60 text-xs mt-1">点击上方按钮创建新任务</p>
            </div>
          ) : (
            <div className="space-y-3">
              {inProgress.map((task, idx) => {
                const pc = PRIORITY_CONFIG[task.priority] || PRIORITY_CONFIG.medium;
                return (
                  <div
                    key={task.id}
                    className="border border-border/50 rounded-lg overflow-hidden animate-fade-in-up group"
                    style={{ animationDelay: `${idx * 60}ms` }}
                  >
                    <div className="flex items-start gap-3 p-3.5">
                      {/* Priority badge */}
                      <div className={`flex items-center justify-center w-8 h-8 rounded-lg ${pc.bg} shrink-0 mt-0.5`}>
                        <span className={`text-xs font-bold ${pc.color}`}>{pc.label}</span>
                      </div>

                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium text-foreground leading-snug">
                          {task.content}
                        </p>
                        <div className="flex items-center gap-2 mt-1.5 text-xs text-muted-foreground">
                          <span>{formatDate(task.start_date)}</span>
                          <span>→</span>
                          <span>{task.end_date ? formatDate(task.end_date) : "至今"}</span>
                          {!task.end_date && (
                            <span className="text-muted-foreground/60">
                              ({daysAgo(task.start_date)} 起)
                            </span>
                          )}
                        </div>

                        {/* Progress bar */}
                        <div className="mt-2.5 flex items-center gap-2.5">
                          <div className="flex-1 h-1.5 rounded-full bg-muted overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all duration-500 ${pc.bar}`}
                              style={{ width: `${task.progress}%` }}
                            />
                          </div>
                          <span className="text-xs font-semibold text-foreground tabular-nums w-9 text-right">
                            {task.progress}%
                          </span>
                        </div>
                      </div>

                      {/* Actions */}
                      <div className="flex items-center gap-0.5 shrink-0">
                        {(task.created_by === String(account?.id) || isAdmin) && (
                          <>
                            <Button
                              variant="ghost"
                              size="icon"
                              className="h-7 w-7 hover:bg-primary/10 hover:text-primary"
                              onClick={() => handleStartEdit(task)}
                            >
                              <Pencil className="h-3 w-3" />
                            </Button>
                            <Button
                              variant="ghost"
                              size="icon"
                              className="h-7 w-7 hover:bg-destructive/10 hover:text-destructive"
                              onClick={() => handleDelete(task.id)}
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

              {/* Completed tasks section */}
              {completed.length > 0 && (
                <div className="mt-4 pt-3 border-t border-border/50">
                  <p className="text-xs font-medium text-muted-foreground mb-2 px-1">
                    已完成 ({completed.length})
                  </p>
                  <div className="space-y-2">
                    {completed.map((task, idx) => {
                      const pc = PRIORITY_CONFIG[task.priority] || PRIORITY_CONFIG.medium;
                      return (
                        <div
                          key={task.id}
                          className="border border-border/30 rounded-lg overflow-hidden animate-fade-in-up opacity-70 group"
                          style={{ animationDelay: `${idx * 40}ms` }}
                        >
                          <div className="flex items-start gap-3 p-3">
                            <div className={`flex items-center justify-center w-8 h-8 rounded-lg ${pc.bg} shrink-0 mt-0.5 opacity-60`}>
                              <span className={`text-xs font-bold ${pc.color}`}>{pc.label}</span>
                            </div>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm text-muted-foreground line-through leading-snug">
                                {task.content}
                              </p>
                              <div className="flex items-center gap-2 mt-1 text-xs text-muted-foreground/60">
                                <span>{formatDate(task.start_date)}</span>
                                <span>→</span>
                                <span>{task.end_date ? formatDate(task.end_date) : "—"}</span>
                              </div>
                            </div>
                            <div className="flex items-center gap-0.5 shrink-0">
                              {(task.created_by === String(account?.id) || isAdmin) && (
                                <>
                                  <Button
                                    variant="ghost"
                                    size="icon"
                                    className="h-7 w-7 hover:bg-primary/10 hover:text-primary"
                                    onClick={() => handleStartEdit(task)}
                                  >
                                    <Pencil className="h-3 w-3" />
                                  </Button>
                                  <Button
                                    variant="ghost"
                                    size="icon"
                                    className="h-7 w-7 hover:bg-destructive/10 hover:text-destructive"
                                    onClick={() => handleDelete(task.id)}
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
    </div>
  );
}
