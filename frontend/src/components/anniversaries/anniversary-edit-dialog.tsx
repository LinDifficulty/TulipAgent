"use client";

import { useRef, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-time-picker";
import { X, Gift, CalendarDays } from "lucide-react";
import { updateAnniversary, AnniversaryData } from "@/lib/api";
import { toLunarDateString } from "@/lib/lunar-utils";
import { ShareSelector } from "@/components/ui/share-selector";

interface AnniversaryEditDialogProps {
  open: boolean;
  onClose: () => void;
  onUpdated: (anniversary: AnniversaryData) => void;
  anniversary: AnniversaryData | null;
}

export function AnniversaryEditDialog({
  open,
  onClose,
  onUpdated,
  anniversary,
}: AnniversaryEditDialogProps) {
  const titleRef = useRef<HTMLInputElement>(null);
  const descRef = useRef<HTMLInputElement>(null);
  const [anniversaryDate, setAnniversaryDate] = useState("");
  const [datePickerOpen, setDatePickerOpen] = useState(false);
  const [repeatRule, setRepeatRule] = useState("yearly");
  const [calendarType, setCalendarType] = useState<"solar" | "lunar">("solar");
  const [scope, setScope] = useState("shared");
  const [sharedWith, setSharedWith] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (open && anniversary) {
      titleRef.current && (titleRef.current.value = anniversary.title);
      descRef.current && (descRef.current.value = anniversary.description || "");
      setAnniversaryDate(anniversary.date);
      setRepeatRule(anniversary.repeat_rule || "yearly");
      setCalendarType((anniversary.calendar_type === "lunar" ? "lunar" : "solar"));
      setScope(anniversary.scope || "shared");
      setSharedWith(anniversary.shared_with || []);
      setError("");
    }
  }, [open, anniversary]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open || !anniversary) return null;

  const handleClose = () => {
    onClose();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = titleRef.current?.value?.trim() ?? "";
    const description = descRef.current?.value?.trim() ?? "";

    if (!title) {
      setError("请输入纪念日名称");
      return;
    }
    if (!anniversaryDate) {
      setError("请选择日期");
      return;
    }

    if (!anniversary.id) return;

    try {
      setSubmitting(true);
      setError("");
      const data: Partial<AnniversaryData> = {
        title,
        description: description || undefined,
        date: anniversaryDate,
        repeat_rule: repeatRule,
        calendar_type: calendarType,
        scope,
        shared_with: scope === "shared" ? sharedWith : undefined,
      };
      const updated = await updateAnniversary(anniversary.id, data);
      onUpdated(updated);
      handleClose();
    } catch (err) {
      setError("修改失败，请重试");
      console.error(err);
    } finally {
      setSubmitting(false);
    }
  };

  const REPEAT_OPTIONS = [
    { value: "yearly", label: "每年" },
    { value: "monthly", label: "每月" },
    { value: "none", label: "不重复" },
  ];

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={handleClose}
      />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 max-h-[85vh] overflow-y-auto animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border sticky top-0 bg-background z-10">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-rose-100 dark:bg-rose-900/30">
              <Gift className="h-4 w-4 text-rose-500" />
            </div>
            <h2 className="text-base font-semibold text-foreground">编辑纪念日</h2>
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
              名称 <span className="text-destructive">*</span>
            </label>
            <input
              ref={titleRef}
              type="text"
              placeholder="例如：结婚纪念日"
              autoFocus
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              描述
            </label>
            <input
              ref={descRef}
              type="text"
              placeholder="可选的补充说明"
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              日期 <span className="text-destructive">*</span>
            </label>
            <button
              type="button"
              onClick={() => setDatePickerOpen(true)}
              className="flex h-10 w-full items-center gap-2 rounded-lg border border-input bg-background px-3 py-2 text-sm text-left transition-all duration-150 hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            >
              <CalendarDays className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className={anniversaryDate ? "text-foreground" : "text-muted-foreground/50"}>
                {anniversaryDate
                  ? calendarType === "lunar"
                    ? toLunarDateString(anniversaryDate)
                    : anniversaryDate
                  : "点击选择"}
              </span>
              {anniversaryDate && (
                <span className={`shrink-0 text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                  calendarType === "lunar"
                    ? "bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400"
                    : "bg-blue-100 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400"
                }`}>
                  {calendarType === "lunar" ? "农历" : "公历"}
                </span>
              )}
            </button>
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              重复
            </label>
            <div className="flex gap-2">
              {REPEAT_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setRepeatRule(opt.value)}
                  className={`flex-1 px-3 py-1.5 rounded-lg text-xs font-medium border transition-all duration-200 ${
                    repeatRule === opt.value
                      ? "bg-rose-100 text-rose-600 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800/30"
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <ShareSelector
            scope={scope}
            sharedWith={sharedWith}
            onScopeChange={setScope}
            onSharedWithChange={setSharedWith}
          />

          {error && (
            <p className="text-sm text-destructive font-medium">{error}</p>
          )}

          <div className="flex justify-end gap-2 pt-2 sticky bottom-0 bg-background pb-1">
            <Button type="button" variant="ghost" onClick={handleClose}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中..." : "保存"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );

  return (
    <>
      {createPortal(dialog, document.body)}
      <DatePicker
        open={datePickerOpen}
        onClose={() => setDatePickerOpen(false)}
        onConfirm={(val) => setAnniversaryDate(val)}
        defaultValue={anniversaryDate}
        showCalendarToggle
        calendarType={calendarType}
        onCalendarTypeChange={setCalendarType}
      />
    </>
  );
}
