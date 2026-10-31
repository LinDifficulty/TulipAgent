"use client";

/* eslint-disable @next/next/no-img-element */

import { useMemo, useState } from "react";
import {
  menuFileUrl,
  type DishData,
  type GroupMember,
  type MenuOrderData,
} from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import {
  CATEGORY_LABELS,
  CATEGORY_STYLES,
  DISH_CATEGORIES,
  formatOrderTime,
  memberName,
} from "./menu-constants";
import {
  ArrowLeft,
  ChevronRight,
  ClipboardList,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Utensils,
  X,
} from "lucide-react";

type MerchantTab = "dishes" | "orders";

interface MerchantPanelProps {
  dishes: DishData[];
  orders: MenuOrderData[];
  members: GroupMember[];
  refreshing: boolean;
  togglingDishId: number | null;
  onBack: () => void;
  onRefresh: () => void;
  onCreateDish: () => void;
  onEditDish: (dish: DishData) => void;
  onDeleteDish: (dish: DishData) => void;
  onToggleAvailable: (dish: DishData) => void;
  onOpenOrder: (orderId: number) => void;
}

const CATEGORY_ORDER = new Map<string, number>(
  DISH_CATEGORIES.map((item, index) => [item.value, index] as const)
);

export function MerchantPanel({
  dishes,
  orders,
  members,
  refreshing,
  togglingDishId,
  onBack,
  onRefresh,
  onCreateDish,
  onEditDish,
  onDeleteDish,
  onToggleAvailable,
  onOpenOrder,
}: MerchantPanelProps) {
  const { account, isAdmin } = useAuth();
  const [tab, setTab] = useState<MerchantTab>("dishes");
  const [search, setSearch] = useState("");

  const canManageDish = (dish: DishData) =>
    isAdmin || (!!account && String(dish.created_by) === String(account.id));

  const sortedDishes = useMemo(() => {
    return [...dishes].sort((a, b) => {
      const orderA = CATEGORY_ORDER.get(a.category) ?? 99;
      const orderB = CATEGORY_ORDER.get(b.category) ?? 99;
      if (orderA !== orderB) return orderA - orderB;
      return a.name.localeCompare(b.name, "zh-CN");
    });
  }, [dishes]);

  const filteredDishes = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    if (!keyword) return sortedDishes;
    return sortedDishes.filter(
      (dish) =>
        dish.name.toLowerCase().includes(keyword) ||
        (dish.description ?? "").toLowerCase().includes(keyword) ||
        dish.tags.some((tag) => tag.toLowerCase().includes(keyword)) ||
        dish.ingredients.some((ingredient) =>
          ingredient.name.toLowerCase().includes(keyword)
        )
    );
  }, [sortedDishes, search]);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-background shadow-sm">
      {/* 顶部：返回 + 标题 + 新增/刷新 */}
      <header className="shrink-0 border-b border-border">
        <div className="flex items-center gap-2 px-2.5 pb-2 pt-2.5">
          <button
            type="button"
            onClick={onBack}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            aria-label="返回点菜"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-bold text-foreground">商家管理</p>
            <p className="truncate text-[10px] text-muted-foreground">
              上传菜品、上下架、看家人想吃什么
            </p>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
            aria-label="刷新"
          >
            <RefreshCw
              className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`}
            />
          </button>
          {tab === "dishes" && (
            <button
              type="button"
              onClick={onCreateDish}
              className="inline-flex shrink-0 items-center gap-1 rounded-full bg-orange-500 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-orange-600"
            >
              <Plus className="h-3.5 w-3.5" />
              新增
            </button>
          )}
        </div>

        <div className="flex gap-1.5 px-2.5 pb-2">
          <button
            type="button"
            onClick={() => setTab("dishes")}
            className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition-colors ${
              tab === "dishes"
                ? "bg-muted text-foreground"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Utensils className="h-3.5 w-3.5" />
            菜品管理
            <span className="rounded-full bg-background px-1.5 text-[10px] text-muted-foreground">
              {dishes.length}
            </span>
          </button>
          <button
            type="button"
            onClick={() => setTab("orders")}
            className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium transition-colors ${
              tab === "orders"
                ? "bg-muted text-foreground"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <ClipboardList className="h-3.5 w-3.5" />
            菜单记录
          </button>
        </div>
      </header>

      {tab === "dishes" ? (
        <>
          <div className="shrink-0 px-3 py-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground/40" />
              <input
                type="text"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="搜索菜名、材料或标签"
                className="flex h-9 w-full rounded-full border border-input bg-muted/40 py-1.5 pl-9 pr-9 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:border-ring/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20"
              />
              {search && (
                <button
                  type="button"
                  onClick={() => setSearch("")}
                  className="absolute right-2 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-full text-muted-foreground/50 transition-colors hover:bg-muted hover:text-foreground"
                  aria-label="清空搜索"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
            {dishes.length === 0 ? (
              <div className="px-4 py-14 text-center">
                <div className="mx-auto mb-3 inline-flex h-16 w-16 items-center justify-center rounded-2xl bg-orange-100 dark:bg-orange-900/30">
                  <Utensils className="h-8 w-8 text-orange-500/60" />
                </div>
                <p className="text-sm font-medium text-foreground">
                  菜单库还是空的
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  上传第一道拿手菜，家人就能点单啦
                </p>
                <button
                  type="button"
                  onClick={onCreateDish}
                  className="mt-4 inline-flex items-center gap-1 rounded-full bg-orange-500 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-orange-600"
                >
                  <Plus className="h-3.5 w-3.5" />
                  上传菜品
                </button>
              </div>
            ) : filteredDishes.length === 0 ? (
              <div className="px-4 py-14 text-center">
                <p className="text-sm text-muted-foreground">没有找到匹配的菜</p>
                <button
                  type="button"
                  onClick={() => setSearch("")}
                  className="mt-2 text-xs text-primary hover:underline"
                >
                  清空搜索
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                {filteredDishes.map((dish) => {
                  const manageable = canManageDish(dish);
                  const toggling = togglingDishId === dish.id;
                  const categoryStyle =
                    CATEGORY_STYLES[dish.category] ?? CATEGORY_STYLES.other;

                  return (
                    <div
                      key={dish.id}
                      className="flex gap-3 rounded-xl border border-border/60 bg-card p-2.5"
                    >
                      <div className="relative h-16 w-16 shrink-0 overflow-hidden rounded-lg bg-muted">
                        {dish.image_url ? (
                          <img
                            src={menuFileUrl(dish.image_url)}
                            alt={dish.name}
                            className={`h-full w-full object-cover ${
                              dish.available ? "" : "opacity-50 grayscale"
                            }`}
                          />
                        ) : (
                          <div className="flex h-full w-full items-center justify-center bg-gradient-to-br from-orange-50 to-amber-100 dark:from-orange-950/30 dark:to-amber-950/20">
                            <Utensils className="h-5 w-5 text-orange-300/70 dark:text-orange-700/60" />
                          </div>
                        )}
                      </div>

                      <div className="flex min-w-0 flex-1 flex-col">
                        <div className="flex items-center gap-1.5">
                          <h4 className="truncate text-sm font-semibold text-foreground">
                            {dish.name}
                          </h4>
                          <span
                            className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${categoryStyle}`}
                          >
                            {CATEGORY_LABELS[dish.category] ?? "其他"}
                          </span>
                          {!dish.available && (
                            <span className="shrink-0 text-[10px] text-muted-foreground">
                              已下架
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 line-clamp-1 text-[11px] text-muted-foreground">
                          {dish.description ||
                            (dish.ingredients.length > 0
                              ? `材料：${dish.ingredients
                                  .map((ingredient) => ingredient.name)
                                  .join("、")}`
                              : "暂无介绍")}
                        </p>

                        <div className="mt-auto flex items-center justify-between gap-2 pt-1.5">
                          <div className="flex min-w-0 items-center gap-1.5 text-[10px] text-muted-foreground/60">
                            <span>{dish.ingredients.length} 种材料</span>
                            {dish.tags.slice(0, 2).map((tag) => (
                              <span
                                key={tag}
                                className="truncate rounded-full bg-muted px-1.5 py-0.5"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>

                          <div className="flex shrink-0 items-center gap-1">
                            {manageable && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => onEditDish(dish)}
                                  className="flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-primary"
                                  aria-label={`编辑${dish.name}`}
                                >
                                  <Pencil className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => onDeleteDish(dish)}
                                  className="flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive"
                                  aria-label={`删除${dish.name}`}
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </>
                            )}

                            {manageable ? (
                              <button
                                type="button"
                                role="switch"
                                aria-checked={dish.available}
                                aria-label={`${dish.name}是否可点`}
                                disabled={toggling}
                                onClick={() => onToggleAvailable(dish)}
                                className={`relative h-5 w-9 shrink-0 rounded-full transition-colors duration-200 disabled:opacity-50 ${
                                  dish.available
                                    ? "bg-emerald-500"
                                    : "bg-muted-foreground/30"
                                }`}
                              >
                                <span
                                  className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all duration-200 ${
                                    dish.available ? "left-[18px]" : "left-0.5"
                                  }`}
                                />
                                {toggling && (
                                  <Loader2 className="absolute inset-0 m-auto h-3 w-3 animate-spin text-white" />
                                )}
                              </button>
                            ) : (
                              <span className="text-[10px] text-muted-foreground/60">
                                {dish.available ? "可点" : "已下架"}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3 pt-2">
            {orders.length === 0 ? (
              <div className="px-4 py-14 text-center">
                <div className="mx-auto mb-3 inline-flex h-16 w-16 items-center justify-center rounded-2xl bg-amber-100 dark:bg-amber-900/30">
                  <ClipboardList className="h-8 w-8 text-amber-500/60" />
                </div>
                <p className="text-sm font-medium text-foreground">
                  还没有人点菜
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  家人下单后会出现在这里
                </p>
              </div>
            ) : (
              <div className="space-y-2">
                {orders.map((order) => {
                  return (
                    <button
                      key={order.id}
                      type="button"
                      onClick={() => onOpenOrder(order.id)}
                      className="w-full rounded-xl border border-border/60 bg-card p-3 text-left transition-colors hover:border-primary/30"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <span className="truncate text-sm font-semibold text-foreground">
                            {order.title}
                          </span>
                          <p className="mt-0.5 text-[10px] text-muted-foreground">
                            {memberName(order.created_by, members, account)} ·{" "}
                            {formatOrderTime(order.created_at)}
                          </p>
                        </div>
                        <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground/30" />
                      </div>

                      {order.items.length > 0 && (
                        <p className="mt-1.5 line-clamp-1 text-[11px] text-muted-foreground">
                          {order.items
                            .slice(0, 8)
                            .map(
                              (item) =>
                                `${item.dish_name}${
                                  item.quantity > 1 ? `×${item.quantity}` : ""
                                }`
                            )
                            .join("、")}
                          {order.items.length > 8 ? "…" : ""}
                        </p>
                      )}

                      <div className="mt-1 flex items-center gap-3 text-[10px] text-muted-foreground/60">
                        <span>{order.dish_count} 道菜</span>
                        <span>共 {order.item_count} 份</span>
                        {order.notes && (
                          <span className="line-clamp-1">
                            备注：{order.notes}
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
