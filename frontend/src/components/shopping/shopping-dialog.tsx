"use client";

import { useRef, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { X, ShoppingCart } from "lucide-react";
import { createShoppingItem, updateShoppingItem, ShoppingItemData } from "@/lib/api";
import { ShareSelector } from "@/components/ui/share-selector";

interface ShoppingDialogProps {
  open: boolean;
  onClose: () => void;
  onCreated?: (item: ShoppingItemData) => void;
  onUpdated?: (item: ShoppingItemData) => void;
  editItem?: ShoppingItemData | null;
}

const CATEGORIES = [
  { value: "online", label: "网购", icon: "🛒" },
  { value: "offline", label: "线下", icon: "🏪" },
];

export function ShoppingDialog({ open, onClose, onCreated, onUpdated, editItem }: ShoppingDialogProps) {
  const isEdit = !!editItem;

  const nameRef = useRef<HTMLInputElement>(null);
  const quantityRef = useRef<HTMLInputElement>(null);
  const notesRef = useRef<HTMLInputElement>(null);
  const [category, setCategory] = useState("offline");
  const [scope, setScope] = useState("shared");
  const [sharedWith, setSharedWith] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  // 弹窗打开时重置/填充表单
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (open) {
      if (editItem) {
        setCategory(editItem.category || "offline");
        setScope(editItem.scope || "shared");
        setSharedWith(editItem.shared_with || []);
      } else {
        setCategory("offline");
        setScope("shared");
        setSharedWith([]);
      }
      setError("");
    }
  }, [open, editItem]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 单独处理 ref 赋值
  useEffect(() => {
    if (open) {
      requestAnimationFrame(() => {
        if (nameRef.current) {
          nameRef.current.value = editItem?.name || "";
        }
        if (quantityRef.current) {
          quantityRef.current.value = editItem?.quantity || "";
        }
        if (notesRef.current) {
          notesRef.current.value = editItem?.notes || "";
        }
      });
    }
  }, [open, editItem]);

  if (!open) return null;

  const handleClose = () => {
    onClose();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = nameRef.current?.value?.trim() ?? "";
    const quantity = quantityRef.current?.value?.trim() ?? "";
    const notes = notesRef.current?.value?.trim() ?? "";

    if (!name) {
      setError("请输入商品名称");
      return;
    }

    try {
      setSubmitting(true);
      setError("");

      if (isEdit && editItem?.id) {
        const updated = await updateShoppingItem(editItem.id, {
          name,
          quantity: quantity || undefined,
          notes: notes || undefined,
          category,
          scope,
          shared_with: scope === "shared" ? sharedWith : undefined,
        });
        onUpdated?.(updated);
      } else {
        const created = await createShoppingItem({
          name,
          quantity: quantity || undefined,
          notes: notes || undefined,
          category,
          scope,
          shared_with: scope === "shared" ? sharedWith : undefined,
        });
        onCreated?.(created);
      }
      handleClose();
    } catch (err) {
      setError(isEdit ? "更新失败，请重试" : "创建失败，请重试");
      console.error(err);
    } finally {
      setSubmitting(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={handleClose}
      />
      {/* Dialog */}
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10 dark:bg-primary/20">
              <ShoppingCart className="h-4 w-4 text-primary" />
            </div>
            <h2 className="text-base font-semibold text-foreground">
              {isEdit ? "编辑购物项" : "添加购物项"}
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
              商品名称 <span className="text-destructive">*</span>
            </label>
            <input
              ref={nameRef}
              type="text"
              placeholder="例如：牛奶"
              autoFocus
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              数量
            </label>
            <input
              ref={quantityRef}
              type="text"
              placeholder="例如：2瓶"
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              备注
            </label>
            <input
              ref={notesRef}
              type="text"
              placeholder="可选的补充说明"
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 placeholder:font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              分类
            </label>
            <div className="flex gap-2">
              {CATEGORIES.map((c) => (
                <button
                  key={c.value}
                  type="button"
                  onClick={() => setCategory(c.value)}
                  className={`flex-1 px-3 py-2 rounded-lg text-sm font-medium border transition-all duration-200 ${
                    category === c.value
                      ? "bg-primary/10 text-primary border-primary/30 dark:bg-primary/20"
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}
                >
                  <span className="mr-1.5">{c.icon}</span>
                  {c.label}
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

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={handleClose}>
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
