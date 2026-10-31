"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { updateMenuOrder, type MenuOrderData } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ShareSelector } from "@/components/ui/share-selector";
import { defaultOrderTitle } from "./menu-constants";
import { Loader2, PencilLine, X } from "lucide-react";

interface OrderEditDialogProps {
  open: boolean;
  order: MenuOrderData | null;
  onClose: () => void;
  onSaved: (order: MenuOrderData) => void;
}

/** 商家端编辑菜单：标题、整单备注、共享范围（创建者或管理员可用） */
export function OrderEditDialog({
  open,
  order,
  onClose,
  onSaved,
}: OrderEditDialogProps) {
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [scope, setScope] = useState("shared");
  const [sharedWith, setSharedWith] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open || !order) return;
    setTitle(order.title || defaultOrderTitle());
    setNotes(order.notes ?? "");
    setScope(order.scope === "personal" ? "personal" : "shared");
    setSharedWith(order.shared_with ?? []);
    setSubmitting(false);
    setError("");
  }, [open, order]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open || !order) return null;

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!title.trim()) {
      setError("菜单标题不能为空");
      return;
    }

    try {
      setSubmitting(true);
      setError("");
      const updated = await updateMenuOrder(order.id, {
        title: title.trim(),
        notes: notes.trim() || null,
        scope,
        shared_with: scope === "shared" ? sharedWith : [],
      });
      onSaved(updated);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSubmitting(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={() => {
          if (!submitting) onClose();
        }}
      />

      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-md mx-4 max-h-[90vh] flex flex-col animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex items-center justify-center w-8 h-8 shrink-0 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <PencilLine className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div className="min-w-0">
              <h2 className="text-base font-semibold text-foreground">
                编辑菜单
              </h2>
              <p className="truncate text-[11px] text-muted-foreground">
                {order.title}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            disabled={submitting}
            className="h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:opacity-40"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <div className="flex-1 space-y-4 overflow-y-auto p-5 scroll-container">
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                菜单标题
              </label>
              <input
                type="text"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder={defaultOrderTitle()}
                maxLength={100}
                disabled={submitting}
                className="flex h-10 w-full rounded-lg border border-input bg-background px-3.5 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 disabled:opacity-60"
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                整单备注
              </label>
              <textarea
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                placeholder="例如：少辣、米饭多盛一碗，可留空"
                rows={2}
                maxLength={500}
                disabled={submitting}
                className="flex w-full rounded-lg border border-input bg-background px-3.5 py-2.5 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none disabled:opacity-60"
              />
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
          </div>

          {/* Footer */}
          <div className="flex justify-end gap-2 px-5 py-3 border-t border-border bg-background shrink-0">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={submitting}
            >
              取消
            </Button>
            <Button type="submit" disabled={submitting} className="gap-1.5">
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              {submitting ? "保存中..." : "保存"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
