"use client";

import { useRef, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-time-picker";
import { X, ClipboardList, CalendarDays, Pencil } from "lucide-react";
import { createTask, updateTask, TaskData } from "@/lib/api";

function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

interface TaskDialogProps {
  open: boolean;
  onClose: () => void;
  onCreated?: (task: TaskData) => void;
  onUpdated?: (task: TaskData) => void;
  editTask?: TaskData | null;
}

const PRIORITIES = [
  { value: "low", label: "低", color: "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800/30" },
  { value: "medium", label: "中", color: "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/30" },
  { value: "high", label: "高", color: "bg-red-100 text-red-700 border-red-200 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800/30" },
];

export function TaskDialog({ open, onClose, onCreated, onUpdated, editTask }: TaskDialogProps) {
  const isEdit = !!editTask;

  const contentRef = useRef<HTMLTextAreaElement>(null);
  const [startDate, setStartDate] = useState(todayStr());
  const [endDate, setEndDate] = useState("");
  const [priority, setPriority] = useState("medium");
  const [progress, setProgress] = useState(0);
  const [startPickerOpen, setStartPickerOpen] = useState(false);
  const [endPickerOpen, setEndPickerOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      setError("");
      if (isEdit && editTask) {
        setStartDate(editTask.start_date);
        setEndDate(editTask.end_date || "");
        setPriority(editTask.priority);
        setProgress(editTask.progress);
        requestAnimationFrame(() => {
          if (contentRef.current) contentRef.current.value = editTask.content;
        });
      } else {
        setStartDate(todayStr());
        setEndDate("");
        setPriority("medium");
        setProgress(0);
        requestAnimationFrame(() => {
          if (contentRef.current) contentRef.current.value = "";
        });
      }
    }
  }, [open, editTask, isEdit]);

  if (!open) return null;

  const handleClose = () => {
    onClose();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const content = contentRef.current?.value?.trim() ?? "";

    if (!content) {
      setError("请输入任务内容");
      return;
    }

    try {
      setSubmitting(true);
      setError("");

      if (isEdit && editTask) {
        const result = await updateTask(editTask.id, {
          content,
          start_date: startDate,
          end_date: endDate || null,
          priority: priority as "low" | "medium" | "high",
          progress,
        });
        onUpdated?.(result);
      } else {
        const result = await createTask({
          content,
          start_date: startDate,
          end_date: endDate || null,
          priority: priority as "low" | "medium" | "high",
          progress,
        });
        onCreated?.(result);
      }
      handleClose();
    } catch (err) {
      setError(isEdit ? "保存失败，请重试" : "创建失败，请重试");
      console.error(err);
    } finally {
      setSubmitting(false);
    }
  };

  const formatDisplayDate = (dateStr: string) => {
    if (!dateStr) return "选择日期";
    const d = new Date(dateStr + "T00:00:00");
    return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`;
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={handleClose}
      />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up max-h-[90vh] overflow-y-auto">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border sticky top-0 bg-background rounded-t-xl z-10">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-100 dark:bg-blue-900/30">
              {isEdit ? (
                <Pencil className="h-4 w-4 text-blue-500" />
              ) : (
                <ClipboardList className="h-4 w-4 text-blue-500" />
              )}
            </div>
            <h2 className="text-base font-semibold text-foreground">
              {isEdit ? "编辑任务" : "添加任务"}
            </h2>
          </div>
          <button
            onClick={handleClose}
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              任务内容 <span className="text-destructive">*</span>
            </label>
            <textarea
              ref={contentRef}
              placeholder="描述你的工作任务..."
              autoFocus
              rows={3}
              className="flex w-full rounded-lg border border-input bg-background px-4 py-2.5 text-sm placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                起始日期
              </label>
              <button
                type="button"
                onClick={() => setStartPickerOpen(true)}
                className="flex h-10 w-full items-center gap-2 rounded-lg border border-input bg-background px-3 py-2 text-sm text-left transition-all duration-150 hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
              >
                <CalendarDays className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                <span className={startDate ? "text-foreground truncate" : "text-muted-foreground/50"}>
                  {startDate ? formatDisplayDate(startDate) : "选择日期"}
                </span>
              </button>
            </div>
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                结束日期
              </label>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() => setEndPickerOpen(true)}
                  className="flex h-10 flex-1 items-center gap-2 rounded-lg border border-input bg-background px-3 py-2 text-sm text-left transition-all duration-150 hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
                >
                  <CalendarDays className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                  <span className={endDate ? "text-foreground truncate" : "text-muted-foreground/50"}>
                    {endDate ? formatDisplayDate(endDate) : "不限"}
                  </span>
                </button>
                {endDate && (
                  <button
                    type="button"
                    onClick={() => setEndDate("")}
                    className="h-10 w-10 shrink-0 rounded-lg border border-input bg-background flex items-center justify-center text-muted-foreground hover:text-destructive hover:border-destructive/40 transition-all duration-150"
                    aria-label="清除结束日期"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              优先级
            </label>
            <div className="flex gap-2">
              {PRIORITIES.map((p) => (
                <button
                  key={p.value}
                  type="button"
                  onClick={() => setPriority(p.value)}
                  className={`flex-1 px-3 py-2 rounded-lg text-sm font-medium border transition-all duration-200 ${
                    priority === p.value
                      ? p.color
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="flex items-center justify-between text-sm font-medium text-foreground mb-1.5">
              <span>进度</span>
              <span className="text-sm font-semibold text-primary tabular-nums">{progress}%</span>
            </label>
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              value={progress}
              onChange={(e) => setProgress(Number(e.target.value))}
              className="w-full h-2 rounded-full bg-muted appearance-none cursor-pointer accent-primary
                [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-5 [&::-webkit-slider-thumb]:h-5
                [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-primary
                [&::-webkit-slider-thumb]:shadow-md [&::-webkit-slider-thumb]:cursor-pointer
                [&::-webkit-slider-thumb]:transition-transform [&::-webkit-slider-thumb]:duration-150
                [&::-webkit-slider-thumb]:hover:scale-110"
            />
            <div className="flex justify-between mt-1">
              <span className="text-[10px] text-muted-foreground">0%</span>
              <span className="text-[10px] text-muted-foreground">50%</span>
              <span className="text-[10px] text-muted-foreground">100%</span>
            </div>
          </div>

          {error && (
            <p className="text-sm text-destructive font-medium">{error}</p>
          )}

          <div className="flex justify-end gap-2 pt-2 sticky bottom-0 bg-background pb-1">
            <Button type="button" variant="ghost" onClick={handleClose}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? (isEdit ? "保存中..." : "创建中...") : (isEdit ? "保存" : "创建")}
            </Button>
          </div>
        </form>
      </div>

      <DatePicker
        open={startPickerOpen}
        onClose={() => setStartPickerOpen(false)}
        onConfirm={(val) => setStartDate(val)}
        defaultValue={startDate}
      />
      <DatePicker
        open={endPickerOpen}
        onClose={() => setEndPickerOpen(false)}
        onConfirm={(val) => setEndDate(val)}
        defaultValue={endDate || todayStr()}
      />
    </div>
  );

  return createPortal(dialog, document.body);
}
