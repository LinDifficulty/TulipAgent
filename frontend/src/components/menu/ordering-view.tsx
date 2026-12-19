"use client";

/* eslint-disable @next/next/no-img-element */

import { useMemo, useState } from "react";
import {
  menuFileUrl,
  type DishData,
  type GroupMember,
  type MenuOrderData,
} from "@/lib/api";
import { ImagePreview } from "@/components/ui/image-preview";
import { QuantityStepper } from "./quantity-stepper";
import { OrderRecordsDialog } from "./order-records-dialog";
import { useBackHandler } from "@/lib/back-navigation";
import { CATEGORY_LABELS, DISH_CATEGORIES } from "./menu-constants";
import {
  ChevronDown,
  ChevronUp,
  ClipboardList,
  Plus,
  Search,
  ShoppingCart,
  Sparkles,
  Store,
  Utensils,
  X,
} from "lucide-react";

interface OrderingViewProps {
  dishes: DishData[];
  orders: MenuOrderData[];
  members: GroupMember[];
  cart: Map<number, number>;
  search: string;
  onSearchChange: (value: string) => void;
  category: string;
  onCategoryChange: (value: string) => void;
  onAdd: (dishId: number) => void;
  onQuantityChange: (dishId: number, quantity: number) => void;
  onClearCart: () => void;
  onCheckout: () => void;
  onOpenOrder: (orderId: number) => void;
  onOpenMerchant: () => void;
  /** 打开「今天吃什么」推荐弹窗 */
  onRecommend: () => void;
}

export function OrderingView({
  dishes,
  orders,
  members,
  cart,
  search,
  onSearchChange,
  category,
  onCategoryChange,
  onAdd,
  onQuantityChange,
  onClearCart,
  onCheckout,
  onOpenOrder,
  onOpenMerchant,
  onRecommend,
}: OrderingViewProps) {
  const [cartOpen, setCartOpen] = useState(false);
  const [ordersOpen, setOrdersOpen] = useState(false);

  const availableDishes = useMemo(
    () => dishes.filter((dish) => dish.available),
    [dishes]
  );

  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const dish of availableDishes) {
      counts[dish.category] = (counts[dish.category] ?? 0) + 1;
    }
    return counts;
  }, [availableDishes]);

  const visibleCategories = useMemo(
    () => DISH_CATEGORIES.filter((item) => (categoryCounts[item.value] ?? 0) > 0),
    [categoryCounts]
  );

  // 分类下已没有可点的菜时回落到「全部」，避免出现空白页
  const activeCategory =
    category !== "all" && (categoryCounts[category] ?? 0) > 0
      ? category
      : "all";

  const cartItems = useMemo(() => {
    const result: { dish: DishData; quantity: number }[] = [];
    cart.forEach((quantity, dishId) => {
      const dish = availableDishes.find((item) => item.id === dishId);
      if (dish) result.push({ dish, quantity });
    });
    return result;
  }, [cart, availableDishes]);

  // 安卓返回键：先收起已选菜品面板
  useBackHandler(() => {
    if (cartOpen && cartItems.length > 0) {
      setCartOpen(false);
      return true;
    }
    return false;
  });

  const cartPortions = cartItems.reduce((sum, item) => sum + item.quantity, 0);
  const showCartPanel = cartOpen && cartItems.length > 0;

  const sections = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    const matchKeyword = (dish: DishData) =>
      dish.name.toLowerCase().includes(keyword) ||
      (dish.description ?? "").toLowerCase().includes(keyword) ||
      dish.tags.some((tag) => tag.toLowerCase().includes(keyword)) ||
      dish.ingredients.some((ingredient) =>
        ingredient.name.toLowerCase().includes(keyword)
      );

    if (keyword) {
      return [
        {
          key: "search",
          emoji: "🔍",
          label: "搜索结果",
          dishes: availableDishes.filter((dish) => matchKeyword(dish)),
        },
      ];
    }
    if (activeCategory !== "all") {
      const meta = DISH_CATEGORIES.find((item) => item.value === activeCategory);
      return [
        {
          key: activeCategory,
          emoji: meta?.emoji ?? "🍽️",
          label: meta?.label ?? "其他",
          dishes: availableDishes.filter(
            (dish) => dish.category === activeCategory
          ),
        },
      ];
    }
    return visibleCategories.map((meta) => ({
      key: meta.value,
      emoji: meta.emoji,
      label: meta.label,
      dishes: availableDishes.filter((dish) => dish.category === meta.value),
    }));
  }, [availableDishes, visibleCategories, activeCategory, search]);

  const resetFilters = () => {
    onSearchChange("");
    onCategoryChange("all");
  };

  return (
    <div className="relative flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-background shadow-sm">
      {/* 顶部：店招 + 搜索 + 商家入口 */}
      <header className="shrink-0 border-b border-border">
        <div className="flex items-center gap-2 px-3 pb-2 pt-2.5">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-orange-100 dark:bg-orange-900/40">
              <Utensils className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold text-foreground">
                家庭小馆
              </p>
              <p className="truncate text-[10px] text-muted-foreground">
                点你想吃的，剩下的交给大厨
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => setOrdersOpen(true)}
              className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border bg-background px-2.5 py-1.5 text-[11px] font-medium text-muted-foreground transition-colors hover:border-orange-300 hover:text-foreground dark:hover:border-orange-800"
            >
              <ClipboardList className="h-3.5 w-3.5" />
              菜单记录
            </button>
            <button
              type="button"
              onClick={onOpenMerchant}
              className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border bg-background px-2.5 py-1.5 text-[11px] font-medium text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
            >
              <Store className="h-3.5 w-3.5" />
              商家管理
            </button>
          </div>
        </div>

        <div className="px-3 pb-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground/40" />
            <input
              type="text"
              value={search}
              onChange={(event) => onSearchChange(event.target.value)}
              placeholder="搜索菜名、材料或标签"
              className="flex h-9 w-full rounded-full border border-input bg-muted/40 py-1.5 pl-9 pr-9 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:border-ring/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20"
            />
            {search && (
              <button
                type="button"
                onClick={() => onSearchChange("")}
                className="absolute right-2 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-full text-muted-foreground/50 transition-colors hover:bg-muted hover:text-foreground"
                aria-label="清空搜索"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
          {availableDishes.length > 0 && (
            <button
              type="button"
              onClick={onRecommend}
              className="mt-2.5 flex w-full items-center justify-center gap-1.5 rounded-full bg-gradient-to-r from-orange-500 to-rose-500 px-4 py-2 text-[13px] font-semibold text-white shadow-sm transition-all hover:from-orange-600 hover:to-rose-600 active:scale-[0.99]"
            >
              <Sparkles className="h-4 w-4" />
              今天吃什么？帮我选几道
            </button>
          )}
        </div>
      </header>

      {/* 主体：左侧分类 + 右侧菜品 */}
      <div className="flex min-h-0 flex-1">
        <nav className="w-[86px] shrink-0 overflow-y-auto border-r border-border bg-muted/30 md:w-24">
          <button
            type="button"
            onClick={() => onCategoryChange("all")}
            className={`relative flex w-full flex-col items-center gap-0.5 px-1 py-3 text-xs transition-colors ${
              activeCategory === "all"
                ? "bg-background font-semibold text-orange-600 dark:text-orange-400"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {activeCategory === "all" && (
              <span className="absolute left-0 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r-full bg-orange-500" />
            )}
            <span>全部</span>
            <span className="text-[9px] font-normal text-muted-foreground/60">
              {availableDishes.length} 道
            </span>
          </button>
          {visibleCategories.map((item) => (
            <button
              key={item.value}
              type="button"
              onClick={() => onCategoryChange(item.value)}
              className={`relative flex w-full flex-col items-center gap-0.5 px-1 py-3 text-xs transition-colors ${
                activeCategory === item.value
                  ? "bg-background font-semibold text-orange-600 dark:text-orange-400"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {activeCategory === item.value && (
                <span className="absolute left-0 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r-full bg-orange-500" />
              )}
              <span className="mr-0.5">{item.emoji}</span>
              <span>{item.label}</span>
              <span className="text-[9px] font-normal text-muted-foreground/60">
                {categoryCounts[item.value]} 道
              </span>
            </button>
          ))}
        </nav>

        <div className="min-w-0 flex-1 overflow-y-auto">
          {availableDishes.length === 0 ? (
            <div className="px-6 py-14 text-center">
              <div className="mx-auto mb-3 inline-flex h-16 w-16 items-center justify-center rounded-2xl bg-orange-100 dark:bg-orange-900/30">
                <Utensils className="h-8 w-8 text-orange-500/60" />
              </div>
              <p className="text-sm font-medium text-foreground">
                菜单库还没有可点的菜
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                去商家管理上传菜品，家人就能点单啦
              </p>
              <button
                type="button"
                onClick={onOpenMerchant}
                className="mt-4 inline-flex items-center gap-1 rounded-full bg-orange-500 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-orange-600"
              >
                <Store className="h-3.5 w-3.5" />
                去商家管理
              </button>
            </div>
          ) : sections.every((section) => section.dishes.length === 0) ? (
            <div className="px-6 py-14 text-center">
              <Utensils className="mx-auto mb-2 h-8 w-8 text-muted-foreground/20" />
              <p className="text-sm text-muted-foreground">没有找到匹配的菜</p>
              <button
                type="button"
                onClick={resetFilters}
                className="mt-2 text-xs text-primary hover:underline"
              >
                清除筛选
              </button>
            </div>
          ) : (
            sections.map((section) =>
              section.dishes.length === 0 ? null : (
                <section key={section.key}>
                  <h3 className="sticky top-0 z-10 flex items-center gap-1.5 border-b border-border/50 bg-background/95 px-3 py-2 text-xs font-semibold text-muted-foreground backdrop-blur-sm">
                    <span>{section.emoji}</span>
                    {section.label}
                    <span className="font-normal text-muted-foreground/50">
                      {section.dishes.length}
                    </span>
                  </h3>
                  <div className="divide-y divide-border/60">
                    {section.dishes.map((dish) => {
                      const quantity = cart.get(dish.id) ?? 0;
                      return (
                        <div key={dish.id} className="flex gap-3 px-3 py-3.5">
                          <div className="relative h-[88px] w-[88px] shrink-0 overflow-hidden rounded-xl bg-muted md:h-24 md:w-24">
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
                                <Utensils className="h-7 w-7 text-orange-300/70 dark:text-orange-700/60" />
                              </div>
                            )}
                          </div>

                          <div className="flex min-w-0 flex-1 flex-col">
                            <h4 className="line-clamp-1 text-[15px] font-semibold leading-snug text-foreground">
                              {dish.name}
                            </h4>
                            {dish.description && (
                              <p className="mt-0.5 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground">
                                {dish.description}
                              </p>
                            )}
                            {dish.tags.length > 0 && (
                              <div className="mt-1 flex flex-wrap gap-1">
                                {dish.tags.slice(0, 2).map((tag) => (
                                  <span
                                    key={tag}
                                    className="rounded-full bg-orange-50 px-1.5 py-0.5 text-[10px] text-orange-600/80 dark:bg-orange-950/30 dark:text-orange-300/80"
                                  >
                                    {tag}
                                  </span>
                                ))}
                              </div>
                            )}

                            <div className="mt-auto flex items-end justify-between gap-2 pt-1.5">
                              <p className="min-w-0 flex-1 truncate text-[10px] text-muted-foreground/60">
                                {dish.ingredients.length > 0
                                  ? `材料：${dish.ingredients
                                      .slice(0, 3)
                                      .map((ingredient) => ingredient.name)
                                      .join("、")}`
                                  : CATEGORY_LABELS[dish.category] ?? "其他"}
                              </p>
                              {quantity > 0 ? (
                                <QuantityStepper
                                  value={quantity}
                                  min={0}
                                  onChange={(next) =>
                                    onQuantityChange(dish.id, next)
                                  }
                                  size="sm"
                                />
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => onAdd(dish.id)}
                                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-rose-500 text-white shadow-sm transition-all hover:bg-rose-600 active:scale-95"
                                  aria-label={`点${dish.name}`}
                                >
                                  <Plus className="h-4 w-4" />
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )
            )
          )}
        </div>
      </div>

      {/* 底部购物车 */}
      <div className="relative z-40 shrink-0 border-t border-border bg-background">
        {/* 已选菜品面板 */}
        {showCartPanel && (
          <>
            <button
              type="button"
              aria-label="收起已选菜品"
              onClick={() => setCartOpen(false)}
              className="absolute inset-x-0 bottom-full z-30 h-[100vh] w-full cursor-default bg-black/40 animate-fade-in"
            />
            <div
              id="cart-item-panel"
              className="absolute inset-x-0 bottom-full z-40 max-h-[46vh] overflow-y-auto rounded-t-2xl border border-b-0 border-border bg-background shadow-[0_-10px_30px_rgba(0,0,0,0.14)] scroll-container animate-fade-in-up"
            >
              <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-border/60 bg-background/95 px-4 py-3 backdrop-blur-sm">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">
                    已选菜品
                  </p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    共 {cartItems.length} 道 · {cartPortions} 份
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <button
                    type="button"
                    onClick={() => {
                      setCartOpen(false);
                      onClearCart();
                    }}
                    className="rounded-md px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                  >
                    清空
                  </button>
                  <button
                    type="button"
                    onClick={() => setCartOpen(false)}
                    aria-label="收起已选菜品"
                    className="flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                  >
                    <ChevronDown className="h-4 w-4" />
                  </button>
                </div>
              </div>

              <div className="divide-y divide-border/60">
                {cartItems.map(({ dish, quantity }) => (
                  <div key={dish.id} className="flex items-center gap-3 px-4 py-3">
                    <div className="h-12 w-12 shrink-0 overflow-hidden rounded-lg bg-muted">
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
                          <Utensils className="h-5 w-5 text-orange-300/70 dark:text-orange-700/60" />
                        </div>
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-foreground">
                        {dish.name}
                      </p>
                      <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
                        {CATEGORY_LABELS[dish.category] ?? "其他"}
                        {dish.ingredients.length > 0 &&
                          ` · ${dish.ingredients
                            .slice(0, 2)
                            .map((ingredient) => ingredient.name)
                            .join("、")}`}
                      </p>
                    </div>
                    <QuantityStepper
                      value={quantity}
                      min={0}
                      onChange={(next) => onQuantityChange(dish.id, next)}
                      size="sm"
                    />
                  </div>
                ))}
              </div>
            </div>
          </>
        )}

        <div className="px-3 py-2.5">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setCartOpen((open) => !open)}
              disabled={cartPortions === 0}
              aria-expanded={showCartPanel}
              aria-controls="cart-item-panel"
              className="flex min-w-0 flex-1 items-center gap-2.5 text-left disabled:cursor-default"
            >
              <div className="relative shrink-0">
                <div
                  className={`flex h-10 w-10 items-center justify-center rounded-full transition-colors ${
                    cartPortions > 0
                      ? "bg-orange-500 text-white shadow-sm"
                      : "bg-muted text-muted-foreground/40"
                  }`}
                >
                  <ShoppingCart className="h-5 w-5" />
                </div>
                {cartPortions > 0 && (
                  <span className="absolute -right-1 -top-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-semibold text-white">
                    {cartPortions}
                  </span>
                )}
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-foreground">
                  {cartPortions > 0
                    ? `已选 ${cartItems.length} 道 · ${cartPortions} 份`
                    : "还没有选菜"}
                </p>
                <p className="truncate text-[11px] text-muted-foreground">
                  {cartPortions > 0
                    ? showCartPanel
                      ? "点击收起已选菜品"
                      : "点击查看已选菜品"
                    : "点菜品的 + 加入购物车"}
                </p>
              </div>

              {cartPortions > 0 && (
                <span className="shrink-0 text-muted-foreground/60">
                  {showCartPanel ? (
                    <ChevronDown className="h-4 w-4" />
                  ) : (
                    <ChevronUp className="h-4 w-4" />
                  )}
                </span>
              )}
            </button>

            {cartPortions > 0 && (
              <button
                type="button"
                onClick={() => {
                  setCartOpen(false);
                  onClearCart();
                }}
                className="shrink-0 text-xs text-muted-foreground transition-colors hover:text-foreground"
              >
                清空
              </button>
            )}

            <button
              type="button"
              onClick={() => {
                setCartOpen(false);
                onCheckout();
              }}
              disabled={cartPortions === 0}
              className="shrink-0 rounded-full bg-rose-500 px-5 py-2 text-sm font-semibold text-white shadow-sm transition-all hover:bg-rose-600 active:scale-[0.98] disabled:bg-muted disabled:text-muted-foreground/50 disabled:shadow-none"
            >
              去下单
            </button>
          </div>
        </div>
      </div>

      <OrderRecordsDialog
        open={ordersOpen}
        orders={orders}
        members={members}
        onClose={() => setOrdersOpen(false)}
        onOpenOrder={(orderId) => {
          setOrdersOpen(false);
          onOpenOrder(orderId);
        }}
      />
    </div>
  );
}
