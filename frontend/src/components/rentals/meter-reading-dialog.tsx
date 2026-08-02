"use client";

import { useRef, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-time-picker";
import { X, Zap, Droplets, Thermometer, Pencil, CalendarDays } from "lucide-react";
import { createMeterReading, updateMeterReading, MeterReadingData } from "@/lib/api";

function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

interface MeterReadingDialogProps {
  open: boolean;
  onClose: () => void;
  onCreated?: (reading: MeterReadingData) => void;
  onUpdated?: (reading: MeterReadingData) => void;
  editData?: MeterReadingData | null;
}

export function MeterReadingDialog({ open, onClose, onCreated, onUpdated, editData }: MeterReadingDialogProps) {
  const [readingDate, setReadingDate] = useState(todayStr());
  const [datePickerOpen, setDatePickerOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const elecRef = useRef<HTMLInputElement>(null);
  const coldRef = useRef<HTMLInputElement>(null);
  const hotRef = useRef<HTMLInputElement>(null);
  const notesRef = useRef<HTMLTextAreaElement>(null);

  const isEditMode = !!editData;

  useEffect(() => {
    if (open) {
      setError("");
      if (isEditMode && editData) {
        setReadingDate(editData.reading_date);
        requestAnimationFrame(() => {
          if (elecRef.current) elecRef.current.value = String(editData.electricity_reading);
          if (coldRef.current) coldRef.current.value = String(editData.cold_water_reading);
          if (hotRef.current) hotRef.current.value = String(editData.hot_water_reading);
          if (notesRef.current) notesRef.current.value = editData.notes ?? "";
        });
      } else {
        setReadingDate(todayStr());
        requestAnimationFrame(() => {
          if (elecRef.current) elecRef.current.value = "";
          if (coldRef.current) coldRef.current.value = "";
          if (hotRef.current) hotRef.current.value = "";
          if (notesRef.current) notesRef.current.value = "";
        });
      }
    }
  }, [open, editData, isEditMode]);

  if (!open) return null;

  const handleClose = () => {
    onClose();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const elec = parseFloat(elecRef.current?.value ?? "");
    const cold = parseFloat(coldRef.current?.value ?? "");
    const hot = parseFloat(hotRef.current?.value ?? "");
    const notes = notesRef.current?.value?.trim() ?? "";

    if (isNaN(elec) || isNaN(cold) || isNaN(hot)) {
      setError("请填写所有表读数（电、凉水、热水）");
      return;
    }

    try {
      setSubmitting(true);
      setError("");

      if (isEditMode && editData) {
        const result = await updateMeterReading(editData.id, {
          reading_date: readingDate,
          electricity_reading: elec,
          cold_water_reading: cold,
          hot_water_reading: hot,
          notes: notes || undefined,
        });
        onUpdated?.(result);
      } else {
        const result = await createMeterReading({
          reading_date: readingDate,
          electricity_reading: elec,
          cold_water_reading: cold,
          hot_water_reading: hot,
          notes: notes || undefined,
        });
        onCreated?.(result);
      }
      handleClose();
    } catch (err) {
      setError(isEditMode ? "保存失败，请重试" : "添加失败，请重试");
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
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 max-h-[85vh] overflow-y-auto animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border sticky top-0 bg-background z-10">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900/30">
              {isEditMode ? (
                <Pencil className="h-4 w-4 text-amber-500" />
              ) : (
                <Zap className="h-4 w-4 text-amber-500" />
              )}
            </div>
            <h2 className="text-base font-semibold text-foreground">
              {isEditMode ? "编辑抄表记录" : "添加抄表记录"}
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
              抄表日期 <span className="text-destructive">*</span>
            </label>
            <button
              type="button"
              onClick={() => setDatePickerOpen(true)}
              className="flex h-10 w-full items-center gap-2 rounded-lg border border-input bg-background px-3 py-2 text-sm text-left transition-all duration-150 hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            >
              <CalendarDays className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className={readingDate ? "text-foreground" : "text-muted-foreground/50"}>
                {readingDate ? formatDisplayDate(readingDate) : "选择日期"}
              </span>
            </button>
          </div>

          <div>
            <label className="flex items-center gap-1.5 text-sm font-medium text-foreground mb-1.5">
              <Zap className="h-3.5 w-3.5 text-amber-500" />
              电表读数（度） <span className="text-destructive">*</span>
            </label>
            <input
              ref={elecRef}
              type="number"
              step="0.1"
              min="0"
              placeholder="当前电表读数"
              autoFocus
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 text-sm font-medium text-foreground mb-1.5">
              <Droplets className="h-3.5 w-3.5 text-blue-500" />
              凉水表读数（吨） <span className="text-destructive">*</span>
            </label>
            <input
              ref={coldRef}
              type="number"
              step="0.1"
              min="0"
              placeholder="当前凉水表读数"
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 text-sm font-medium text-foreground mb-1.5">
              <Thermometer className="h-3.5 w-3.5 text-red-500" />
              热水表读数（吨） <span className="text-destructive">*</span>
            </label>
            <input
              ref={hotRef}
              type="number"
              step="0.1"
              min="0"
              placeholder="当前热水表读数"
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              备注
            </label>
            <textarea
              ref={notesRef}
              placeholder="可选备注..."
              rows={2}
              className="flex w-full rounded-lg border border-input bg-background px-4 py-2 text-sm placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none"
            />
          </div>

          {error && (
            <p className="text-sm text-destructive font-medium">{error}</p>
          )}

          <div className="flex justify-end gap-2 pt-2 sticky bottom-0 bg-background pb-1">
            <Button type="button" variant="ghost" onClick={handleClose}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? (isEditMode ? "保存中..." : "添加中...") : (isEditMode ? "保存" : "添加")}
            </Button>
          </div>
        </form>
      </div>

      <DatePicker
        open={datePickerOpen}
        onClose={() => setDatePickerOpen(false)}
        onConfirm={(val) => setReadingDate(val)}
        defaultValue={readingDate}
      />
    </div>
  );

  return createPortal(dialog, document.body);
}
