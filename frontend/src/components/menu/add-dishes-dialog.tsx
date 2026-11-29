"use client";

/* eslint-disable @next/next/no-img-element */

import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import {
  addMenuOrderItems,
  menuFileUrl,
  type DishData,
  type MenuOrderData,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ImagePreview } from "@/components/ui/image-preview";
import { QuantityStepper } from "./quantity-stepper";
import { CATEGORY_LABELS, CATEGORY_STYLES } from "./menu-constants";
import {
  Check,
  Loader2,
  Plus,
  Search,
  Utensils,
  X,
} from "lucide-react";

interface AddDishesDialogProps {
  open: boolean;
  orderId: number;
  dishes: DishData[];
  onClose: () => void;
  onAdded: (order: MenuOrderData) => void;
}

export function AddDishesDialog({
  open,
  orderId,
  dishes,
  onClose,
  onAdded,
}: AddDishesDialogProps) {
  const [selected, setSelected] = useState<Map<number, number>>(() => new Map());
  const [search, setSearch] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;
    setSelected(new Map());
    setSearch("");
    setSubmitting(false);
    setError("");
  }, [open]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const filteredDishes = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    return dishes.filter((dish) => {
      if (!dish.available) return false;
      if (!keyword) return true;
      return (
        dish.name.toLowerCase().includes(keyword) ||
        (dish.description ?? "").toLowerCase().includes(keyword) ||
        dish.tags.some((tag) => tag.toLowerCase().includes(keyword))
      );
    });
  }, [dishes, search]);

  if (!open) return null;

  const setQuantity = (dishId: number, quantity: number) => {
    setSelected((prev) => {
      const next = new Map(prev);
      if (quantity <= 0) next.delete(dishId);
      else next.set(dishId, Math.min(99, quantity));
      return next;
    });
  };

  const toggleDish = (dishId: number) => {
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(dishId)) next.delete(dishId);
      else next.set(dishId, 1);
      return next;
    });
  };

  const selectedCount = selected.size;
  const totalPortions = Array.from(selected.values()).reduce(
    (sum, quantity) => sum + quantity,
    0
  );

  const handleSubmit = async () => {
    if (selected.size === 0) {
      setError("请选择要加的菜");
      return;
    }

    try {
      setSubmitting(true);
      setError("");
      const order = await addMenuOrderItems(
        orderId,
        Array.from(selected.entries()).map(([dishId, quantity]) => ({
          dish_id: dishId,
          quantity,
        }))
      );
      onAdded(order);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "加菜失败，请重试");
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

      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-md mx-4 max-h-[88vh] flex flex-col animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <Plus className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">
                继续点菜
              </h2>
              <p className="text-[11px] text-muted-foreground">
                从菜单库加几道菜到这张菜单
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

        {/* Search */}
        <div className="px-5 pt-4 shrink-0">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground/40" />
            <input
              type="text"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索菜名、介绍或标签"
              className="flex h-10 w-full rounded-lg border border-input bg-background pl-9 pr-3.5 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
            />
          </div>
        </div>

        {/* Dish list */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-2">
          {filteredDishes.length === 0 ? (
            <div className="text-center py-10">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <Utensils className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-sm text-muted-foreground">
                {dishes.length === 0
                  ? "菜单库还是空的，先去上传菜品吧"
                  : "没有找到可点的菜"}
              </p>
            </div>
          ) : (
            filteredDishes.map((dish) => {
              const quantity = selected.get(dish.id) ?? 0;
              const picked = quantity > 0;
              return (
                <div
                  key={dish.id}
                  className={`flex items-center gap-3 p-2.5 rounded-xl border transition-all duration-150 ${
                    picked
                      ? "border-orange-200 bg-orange-50/60 dark:border-orange-900/40 dark:bg-orange-950/20"
                      : "border-border/60 bg-background hover:bg-muted/30"
                  }`}
                >
                  {dish.image_url ? (
                    <ImagePreview
                      src={menuFileUrl(dish.image_url)}
                      alt={dish.name}
                      className="relative flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-muted"
                    >
                      <img
                        src={menuFileUrl(dish.image_url)}
                        alt={dish.name}
                        className="h-full w-full object-cover"
                      />
                      {picked && (
                        <span className="absolute inset-0 bg-orange-500/20 flex items-center justify-center">
                          <span className="h-5 w-5 rounded-full bg-orange-500 text-white flex items-center justify-center">
                            <Check className="h-3 w-3" />
                          </span>
                        </span>
                      )}
                    </ImagePreview>
                  ) : (
                    <button
                      type="button"
                      onClick={() => toggleDish(dish.id)}
                      disabled={submitting}
                      className="relative h-12 w-12 shrink-0 rounded-lg bg-muted overflow-hidden flex items-center justify-center"
                      aria-label={picked ? `取消选择${dish.name}` : `选择${dish.name}`}
                    >
                      <Utensils className="h-5 w-5 text-muted-foreground/25" />
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={() => toggleDish(dish.id)}
                    disabled={submitting}
                    className="flex-1 min-w-0 text-left"
                  >
                    <div className="flex items-center gap-1.5">
                      <p className="text-sm font-medium text-foreground truncate">
                        {dish.name}
                      </p>
                      <span
                        className={`shrink-0 text-[10px] px-1.5 py-0.5 rounded-full border ${
                          CATEGORY_STYLES[dish.category] ?? CATEGORY_STYLES.other
                        }`}
                      >
                        {CATEGORY_LABELS[dish.category] ?? "其他"}
                      </span>
                    </div>
                    {(dish.tags.length > 0 || dish.description) && (
                      <p className="text-[11px] text-muted-foreground truncate mt-0.5">
                        {dish.tags.length > 0
                          ? dish.tags.slice(0, 3).join(" · ")
                          : dish.description}
                      </p>
                    )}
                  </button>

                  {picked ? (
                    <QuantityStepper
                      value={quantity}
                      onChange={(next) => setQuantity(dish.id, next)}
                      size="sm"
                      disabled={submitting}
                    />
                  ) : (
                    <button
                      type="button"
                      onClick={() => toggleDish(dish.id)}
                      disabled={submitting}
                      className="h-8 px-3 shrink-0 rounded-lg bg-primary/10 text-primary text-xs font-medium hover:bg-primary/15 transition-colors disabled:opacity-40"
                    >
                      点
                    </button>
                  )}
                </div>
              );
            })
          )}

          {error && (
            <p className="text-sm text-destructive font-medium pt-1">{error}</p>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 px-5 py-3 border-t border-border shrink-0">
          <p className="text-[11px] text-muted-foreground">
            {selectedCount > 0
              ? `已选 ${selectedCount} 道 · 共 ${totalPortions} 份`
              : "选择要加的菜"}
          </p>
          <div className="flex gap-2">
            <Button
              variant="ghost"
              onClick={onClose}
              disabled={submitting}
            >
              取消
            </Button>
            <Button
              onClick={handleSubmit}
              disabled={submitting || selectedCount === 0}
              className="gap-1.5"
            >
              {submitting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              {submitting ? "添加中..." : "加入菜单"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
