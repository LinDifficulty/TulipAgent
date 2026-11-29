"use client";

/* eslint-disable @next/next/no-img-element */

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  createMenuOrder,
  menuFileUrl,
  type MenuOrderData,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ImagePreview } from "@/components/ui/image-preview";
import type { MenuCartItem } from "./menu-constants";
import { Check, Loader2, ShoppingCart, Utensils, X } from "lucide-react";

interface OrderCreateDialogProps {
  open: boolean;
  items: MenuCartItem[];
  onClose: () => void;
  onCreated: (order: MenuOrderData) => void;
}

/** 顾客端下单确认：只看菜品，一键确认，标题/备注/共享范围在商家端菜单详情里调整 */
export function OrderCreateDialog({
  open,
  items,
  onClose,
  onCreated,
}: OrderCreateDialogProps) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;
    setSubmitting(false);
    setError("");
  }, [open]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open) return null;

  const totalPortions = items.reduce((sum, item) => sum + item.quantity, 0);

  const handleSubmit = async () => {
    if (items.length === 0) {
      setError("请至少点一道菜");
      return;
    }

    try {
      setSubmitting(true);
      setError("");
      const order = await createMenuOrder({
        items: items.map((item) => ({
          dish_id: item.dish.id,
          quantity: item.quantity,
        })),
      });
      onCreated(order);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "下单失败，请重试");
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
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <ShoppingCart className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">
                确认下单
              </h2>
              <p className="text-[11px] text-muted-foreground">
                {items.length} 道菜 · 共 {totalPortions} 份
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            disabled={submitting}
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:opacity-40"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 菜品清单 */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4 scroll-container">
          {items.length === 0 ? (
            <div className="text-center py-10">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <ShoppingCart className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-sm text-muted-foreground">
                还没有点菜，先去菜单库挑几道吧
              </p>
            </div>
          ) : (
            <>
              <div className="rounded-xl border border-border/60 divide-y divide-border/50 overflow-hidden">
                {items.map(({ dish, quantity }) => (
                  <div
                    key={dish.id}
                    className="flex items-center gap-3 p-3 bg-background"
                  >
                    <div className="h-12 w-12 shrink-0 rounded-lg bg-muted overflow-hidden flex items-center justify-center">
                      {dish.image_url ? (
                        <ImagePreview
                          src={menuFileUrl(dish.image_url)}
                          alt={dish.name}
                          className="block h-full w-full cursor-zoom-in"
                        >
                          <img
                            src={menuFileUrl(dish.image_url)}
                            alt={dish.name}
                            className="h-full w-full object-cover"
                          />
                        </ImagePreview>
                      ) : (
                        <Utensils className="h-5 w-5 text-muted-foreground/25" />
                      )}
                    </div>
                    <p className="flex-1 min-w-0 truncate text-sm font-medium text-foreground">
                      {dish.name}
                    </p>
                    <span className="shrink-0 text-sm font-semibold tabular-nums text-foreground">
                      ×{quantity}
                    </span>
                  </div>
                ))}
              </div>
              <p className="text-[11px] leading-relaxed text-muted-foreground/70">
                确认即完成点单，家人可在「菜单记录」里看到；标题、备注和共享范围可以之后在菜单详情里调整。
              </p>
              {error && (
                <p className="text-sm text-destructive font-medium">{error}</p>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="flex px-5 py-3 border-t border-border bg-background shrink-0">
          <Button
            type="button"
            onClick={handleSubmit}
            disabled={submitting || items.length === 0}
            className="w-full gap-1.5"
          >
            {submitting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Check className="h-4 w-4" />
            )}
            {submitting ? "下单中..." : "确认下单"}
          </Button>
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
