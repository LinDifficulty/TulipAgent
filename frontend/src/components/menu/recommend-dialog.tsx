"use client";

/* eslint-disable @next/next/no-img-element */

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  createMenuOrder,
  getMenuRecommendation,
  menuFileUrl,
  type MenuOrderData,
  type MenuRecommendationItem,
  type MenuRecommendationResult,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ImagePreview } from "@/components/ui/image-preview";
import { showToast } from "@/lib/toast";
import { CATEGORY_LABELS, CATEGORY_STYLES } from "./menu-constants";
import {
  Check,
  Loader2,
  RefreshCw,
  ShoppingCart,
  Sparkles,
  Utensils,
  X,
} from "lucide-react";

interface RecommendDialogProps {
  open: boolean;
  onClose: () => void;
  /** 把推荐菜品加入购物车（每道 +1，与已有购物车合并） */
  onAddToCart: (dishIds: number[]) => void;
  /** 直接按推荐菜品下单成功 */
  onOrdered: (order: MenuOrderData) => void;
}

const COUNT_OPTIONS = [1, 2, 3, 4];
const DEFAULT_COUNT = 3;

/** 家庭小馆「今天吃什么」推荐弹窗 */
export function RecommendDialog({
  open,
  onClose,
  onAddToCart,
  onOrdered,
}: RecommendDialogProps) {
  const [count, setCount] = useState(DEFAULT_COUNT);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<MenuRecommendationResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [ordering, setOrdering] = useState(false);
  const requestSeqRef = useRef(0);

  const fetchRecommendation = useCallback(
    async (nextCount: number, nextAttempt: number, excludeIds: number[]) => {
      const seq = ++requestSeqRef.current;
      setLoading(true);
      setError("");
      try {
        const data = await getMenuRecommendation({
          count: nextCount,
          attempt: nextAttempt,
          excludeIds,
        });
        if (seq !== requestSeqRef.current) return;
        setResult(data);
      } catch (err) {
        if (seq !== requestSeqRef.current) return;
        setResult(null);
        setError(
          err instanceof Error && err.message ? err.message : "获取推荐失败，请稍后再试"
        );
      } finally {
        if (seq === requestSeqRef.current) setLoading(false);
      }
    },
    []
  );

  // 打开 / 切换数量时重新推荐
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) {
      requestSeqRef.current += 1;
      return;
    }
    setAttempt(0);
    setResult(null);
    setError("");
    setOrdering(false);
    void fetchRecommendation(DEFAULT_COUNT, 0, []);
    setCount(DEFAULT_COUNT);
  }, [open, fetchRecommendation]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open || typeof document === "undefined") return null;

  const items: MenuRecommendationItem[] = result?.items ?? [];

  const handleCountChange = (next: number) => {
    if (next === count || loading) return;
    setCount(next);
    setAttempt(0);
    void fetchRecommendation(next, 0, []);
  };

  const handleShuffle = () => {
    if (loading) return;
    const nextAttempt = attempt + 1;
    const excludeIds = Array.from(
      new Set([
        ...items.map((item) => item.dish.id),
      ])
    );
    setAttempt(nextAttempt);
    void fetchRecommendation(count, nextAttempt, excludeIds);
  };

  const dishIds = items.map((item) => item.dish.id);

  const handleAddToCart = () => {
    if (dishIds.length === 0) return;
    onAddToCart(dishIds);
    showToast(`已把 ${dishIds.length} 道推荐菜加入购物车`);
    onClose();
  };

  const handleDirectOrder = async () => {
    if (dishIds.length === 0 || ordering) return;
    setOrdering(true);
    setError("");
    try {
      const order = await createMenuOrder({
        items: dishIds.map((dishId) => ({ dish_id: dishId, quantity: 1 })),
      });
      onOrdered(order);
      onClose();
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "下单失败，请重试");
    } finally {
      setOrdering(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={() => {
          if (!ordering) onClose();
        }}
      />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-lg mx-4 max-h-[88vh] flex flex-col overflow-hidden animate-fade-in-up">
        {/* 头部 */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <Sparkles className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">
                今天吃什么
              </h2>
              <p className="text-[11px] text-muted-foreground">
                参考最近点过的菜单，帮你从家庭小馆里挑几道
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            disabled={ordering}
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:opacity-40"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 数量选择 */}
        <div className="flex items-center gap-2 px-5 py-3 border-b border-border/60 shrink-0">
          <span className="text-xs text-muted-foreground shrink-0">
            想点几道菜
          </span>
          <div className="flex gap-1.5 flex-1">
            {COUNT_OPTIONS.map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => handleCountChange(option)}
                disabled={loading || ordering}
                className={`flex-1 px-2 py-1.5 rounded-lg text-xs font-medium border transition-all duration-200 disabled:opacity-60 ${
                  count === option
                    ? "bg-orange-100 text-orange-700 border-orange-200 dark:bg-orange-950/40 dark:text-orange-300 dark:border-orange-800/40"
                    : "bg-background text-muted-foreground border-border hover:border-orange-300/60"
                }`}
              >
                {option} 道
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={handleShuffle}
            disabled={loading || ordering}
            className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border border-border bg-background text-muted-foreground hover:text-foreground hover:border-orange-300 transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            换一批
          </button>
        </div>

        {/* 内容 */}
        <div className="flex-1 overflow-y-auto p-4 space-y-2.5 scroll-container">
          {loading && items.length === 0 ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-20 rounded-xl shimmer bg-muted/30" />
              ))}
            </div>
          ) : error && items.length === 0 ? (
            <div className="text-center py-10">
              <p className="text-sm text-destructive">{error}</p>
              <Button
                variant="ghost"
                size="sm"
                className="mt-2"
                onClick={() => void fetchRecommendation(count, attempt, [])}
              >
                重试
              </Button>
            </div>
          ) : items.length === 0 ? (
            <div className="text-center py-10">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-orange-100 dark:bg-orange-900/30 mb-3">
                <Utensils className="h-7 w-7 text-orange-500/50" />
              </div>
              <p className="text-sm text-muted-foreground">
                {result?.message || "菜单库还没有可点的菜，先去商家管理上传菜品吧"}
              </p>
            </div>
          ) : (
            <>
              {items.map((item, index) => {
                const dish = item.dish;
                return (
                  <div
                    key={dish.id}
                    className="flex gap-3 p-3 rounded-xl border border-border/60 bg-background transition-all duration-200 animate-fade-in-up"
                    style={{ animationDelay: `${index * 60}ms` }}
                  >
                    <div className="relative h-[72px] w-[72px] shrink-0 overflow-hidden rounded-lg bg-muted">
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
                        <div className="flex h-full w-full items-center justify-center bg-gradient-to-br from-orange-50 to-amber-100 dark:from-orange-950/30 dark:to-amber-950/20">
                          <Utensils className="h-6 w-6 text-orange-300/70 dark:text-orange-700/60" />
                        </div>
                      )}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <h4 className="text-sm font-semibold text-foreground truncate">
                          {dish.name}
                        </h4>
                        <span
                          className={`shrink-0 inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${
                            CATEGORY_STYLES[dish.category] || CATEGORY_STYLES.other
                          }`}
                        >
                          {item.slot_label}
                        </span>
                        <span className="shrink-0 text-[10px] text-muted-foreground/60">
                          {CATEGORY_LABELS[dish.category] ?? "其他"}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] text-orange-700/90 dark:text-orange-300/90 leading-relaxed">
                        {item.reason}
                      </p>
                      {dish.ingredients.length > 0 && (
                        <p className="mt-0.5 truncate text-[10px] text-muted-foreground/60">
                          材料：
                          {dish.ingredients
                            .slice(0, 4)
                            .map((ingredient) => ingredient.name)
                            .join("、")}
                        </p>
                      )}
                    </div>
                  </div>
                );
              })}
              {result?.message && (
                <p className="text-[11px] text-amber-600 dark:text-amber-400 text-center pt-1">
                  {result.message}
                </p>
              )}
              {error && (
                <p className="text-xs text-destructive text-center pt-1">{error}</p>
              )}
            </>
          )}
        </div>

        {/* 底部操作 */}
        <div className="flex items-center gap-2 px-5 py-3 border-t border-border shrink-0">
          <button
            type="button"
            onClick={handleAddToCart}
            disabled={dishIds.length === 0 || loading || ordering}
            className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-full border border-border bg-background px-4 py-2 text-xs font-semibold text-foreground transition-colors hover:bg-muted disabled:opacity-40 disabled:pointer-events-none"
          >
            <ShoppingCart className="h-3.5 w-3.5" />
            加入购物车
          </button>
          <button
            type="button"
            onClick={() => void handleDirectOrder()}
            disabled={dishIds.length === 0 || loading || ordering}
            className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-full bg-rose-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:bg-rose-600 active:scale-[0.98] disabled:opacity-40 disabled:shadow-none"
          >
            {ordering ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Check className="h-3.5 w-3.5" />
            )}
            {ordering ? "下单中..." : "直接下单"}
          </button>
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
