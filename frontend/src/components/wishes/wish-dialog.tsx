"use client";

import { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { X, Sparkles } from "lucide-react";
import { createWish, updateWish, WishInput, WishItemData } from "@/lib/api";
import { ShareSelector } from "@/components/ui/share-selector";

interface WishDialogProps {
  open: boolean;
  onClose: () => void;
  onCreated?: (item: WishItemData) => void;
  onUpdated?: (item: WishItemData) => void;
  editItem?: WishItemData | null;
}

export const WISH_CATEGORIES = [
  { value: "wish", label: "心愿", icon: "🌠" },
  { value: "gift", label: "礼物", icon: "🎁" },
];

export const WISH_STATUSES = [
  { value: "wanted", label: "想要", color: "rose" },
  { value: "planned", label: "已准备", color: "amber" },
  { value: "received", label: "已实现", color: "emerald" },
];

export const WISH_STATUS_STYLES: Record<string, string> = {
  wanted:
    "bg-rose-100 text-rose-600 border-rose-200 dark:bg-rose-900/30 dark:text-rose-300 dark:border-rose-800/30",
  planned:
    "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:border-amber-800/30",
  received:
    "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-300 dark:border-emerald-800/30",
};

export function wishCategoryLabel(value: string): string {
  return WISH_CATEGORIES.find((c) => c.value === value)?.label || value;
}

export function wishStatusLabel(value: string): string {
  return WISH_STATUSES.find((s) => s.value === value)?.label || value;
}

const URL_PATTERN = /^https?:\/\/.+/i;

function sameIds(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  const sortedA = [...a].sort();
  const sortedB = [...b].sort();
  return sortedA.every((id, index) => id === sortedB[index]);
}

export function WishDialog({
  open,
  onClose,
  onCreated,
  onUpdated,
  editItem,
}: WishDialogProps) {
  const isEdit = !!editItem;
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [url, setUrl] = useState("");
  const [price, setPrice] = useState("");
  const [category, setCategory] = useState("wish");
  const [status, setStatus] = useState("wanted");
  const [scope, setScope] = useState("personal");
  const [sharedWith, setSharedWith] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;
    if (editItem) {
      setTitle(editItem.title || "");
      setDescription(editItem.description || "");
      setUrl(editItem.url || "");
      setPrice(
        editItem.price !== null && editItem.price !== undefined
          ? String(editItem.price)
          : ""
      );
      setCategory(editItem.category || "wish");
      setStatus(editItem.status || "wanted");
      setScope(editItem.scope === "shared" ? "shared" : "personal");
      setSharedWith(editItem.shared_with || []);
    } else {
      setTitle("");
      setDescription("");
      setUrl("");
      setPrice("");
      setCategory("wish");
      setStatus("wanted");
      setScope("personal");
      setSharedWith([]);
    }
    setError("");
  }, [open, editItem]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      setError("请填写愿望或礼物的名称");
      return;
    }
    if (scope === "shared" && sharedWith.length === 0) {
      setError("共享时请至少选择一位共享成员");
      return;
    }
    const trimmedUrl = url.trim();
    if (trimmedUrl && !URL_PATTERN.test(trimmedUrl)) {
      setError("链接需要以 http:// 或 https:// 开头");
      return;
    }
    let priceValue: number | null = null;
    if (price.trim()) {
      const parsed = Number(price);
      if (!Number.isFinite(parsed) || parsed < 0) {
        setError("价格需要是不小于 0 的数字");
        return;
      }
      priceValue = Math.round(parsed * 100) / 100;
    }

    const payload: WishInput = {
      title: trimmedTitle,
      description: description.trim() || null,
      url: trimmedUrl || null,
      price: priceValue,
      category,
      status,
    };
    // 编辑时只有用户实际改动了共享范围才回传 scope/shared_with，
    // 避免仅修改标题等内容时重新校验（并可能淘汰）已有共享对象。
    const initialScope = editItem?.scope === "shared" ? "shared" : "personal";
    const initialSharedWith = editItem?.shared_with || [];
    if (
      !isEdit ||
      scope !== initialScope ||
      !sameIds(sharedWith, initialSharedWith)
    ) {
      payload.scope = scope;
      payload.shared_with = scope === "shared" ? sharedWith : [];
    }

    try {
      setSubmitting(true);
      setError("");
      if (isEdit && editItem) {
        const updated = await updateWish(editItem.id, payload);
        onUpdated?.(updated);
      } else {
        const created = await createWish(payload);
        onCreated?.(created);
      }
      onClose();
    } catch (err) {
      setError(
        (err instanceof Error ? err.message : "") ||
          (isEdit ? "更新失败，请重试" : "创建失败，请重试")
      );
    } finally {
      setSubmitting(false);
    }
  };

  const inputClass =
    "flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50";

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={onClose}
      />
      {/* Dialog */}
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 max-h-[90dvh] flex flex-col overflow-hidden animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0 bg-background">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-pink-100 dark:bg-pink-900/40">
              <Sparkles className="h-4 w-4 text-pink-600 dark:text-pink-400" />
            </div>
            <h2 className="text-base font-semibold text-foreground">
              {isEdit ? "编辑愿望" : "添加愿望"}
            </h2>
          </div>
          <button
            onClick={onClose}
            aria-label="关闭"
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="flex flex-col min-h-0 flex-1">
          <div className="flex-1 overflow-y-auto p-5 space-y-4 scroll-container">
          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              名称 <span className="text-destructive">*</span>
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="例如：拍立得相机 / 一起去看一次海"
              maxLength={200}
              autoFocus
              className={inputClass}
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              分类
            </label>
            <div className="flex gap-2">
              {WISH_CATEGORIES.map((c) => (
                <button
                  key={c.value}
                  type="button"
                  onClick={() => setCategory(c.value)}
                  aria-pressed={category === c.value}
                  className={`flex-1 px-3 py-2 rounded-lg text-sm font-medium border transition-all duration-200 ${
                    category === c.value
                      ? "bg-pink-100 text-pink-600 border-pink-200 dark:bg-pink-950/40 dark:text-pink-300 dark:border-pink-800/30"
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}
                >
                  <span className="mr-1.5">{c.icon}</span>
                  {c.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              状态
            </label>
            <div className="flex gap-2">
              {WISH_STATUSES.map((s) => (
                <button
                  key={s.value}
                  type="button"
                  onClick={() => setStatus(s.value)}
                  aria-pressed={status === s.value}
                  className={`flex-1 px-3 py-2 rounded-lg text-sm font-medium border transition-all duration-200 ${
                    status === s.value
                      ? WISH_STATUS_STYLES[s.value]
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              价格（可选）
            </label>
            <input
              type="number"
              inputMode="decimal"
              min="0"
              step="0.01"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              placeholder="例如：399"
              className={inputClass}
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              链接（可选）
            </label>
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://..."
              maxLength={1000}
              className={inputClass}
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              备注（可选）
            </label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="为什么想要它，或者一些小心愿"
              rows={3}
              maxLength={2000}
              className="flex w-full rounded-lg border border-input bg-background px-4 py-2.5 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none"
            />
          </div>

          <ShareSelector
            scope={scope}
            sharedWith={sharedWith}
            onScopeChange={setScope}
            onSharedWithChange={setSharedWith}
            targetedOnly
          />

          {error && (
            <p className="text-sm text-destructive font-medium">{error}</p>
          )}
          </div>

          <div className="shrink-0 flex justify-end gap-2 px-5 py-3 border-t border-border bg-background">
            <Button type="button" variant="ghost" onClick={onClose}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting
                ? isEdit
                  ? "保存中..."
                  : "创建中..."
                : isEdit
                  ? "保存"
                  : "创建"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
