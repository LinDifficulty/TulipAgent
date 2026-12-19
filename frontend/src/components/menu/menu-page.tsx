"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  deleteDish,
  getDishes,
  getGroupMembers,
  getMenuOrders,
  updateDish,
  type DishData,
  type GroupMember,
  type MenuOrderData,
} from "@/lib/api";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { useBackHandler } from "@/lib/back-navigation";
import { showToast } from "@/lib/toast";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DishDialog } from "./dish-dialog";
import { OrderCreateDialog } from "./order-create-dialog";
import { OrderDetailDialog } from "./order-detail-dialog";
import { OrderingView } from "./ordering-view";
import { MerchantPanel } from "./merchant-panel";
import { RecommendDialog } from "./recommend-dialog";
import type { MenuCartItem } from "./menu-constants";
import { Loader2, X } from "lucide-react";

type MenuView = "order" | "manage";

export function MenuPage() {
  const [view, setView] = useState<MenuView>("order");
  const [dishes, setDishes] = useState<DishData[]>([]);
  const [orders, setOrders] = useState<MenuOrderData[]>([]);
  const [members, setMembers] = useState<GroupMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");

  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");

  const [cart, setCart] = useState<Map<number, number>>(() => new Map());
  const [dishDialogOpen, setDishDialogOpen] = useState(false);
  const [editingDish, setEditingDish] = useState<DishData | null>(null);
  const [orderDialogOpen, setOrderDialogOpen] = useState(false);
  const [recommendOpen, setRecommendOpen] = useState(false);
  const [detailOrderId, setDetailOrderId] = useState<number | null>(null);
  const [deletingDish, setDeletingDish] = useState<DishData | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [togglingDishId, setTogglingDishId] = useState<number | null>(null);

  const loadAll = useCallback(async (silent = false) => {
    try {
      if (silent) setRefreshing(true);
      else setLoading(true);

      const [dishList, orderList, memberList] = await Promise.all([
        getDishes(),
        getMenuOrders({ limit: 50 }),
        getGroupMembers().catch(() => [] as GroupMember[]),
      ]);

      setDishes(dishList);
      setOrders(orderList);
      setMembers(memberList);
      // 菜品被删除或下架后，不再保留在购物车里
      setCart((prev) => {
        const next = new Map(prev);
        prev.forEach((_quantity, dishId) => {
          const dish = dishList.find((item) => item.id === dishId);
          if (!dish || !dish.available) next.delete(dishId);
        });
        return next;
      });
      // 当前分类里已经没有可点的菜时回到「全部」
      setCategory((prev) =>
        prev === "all" ||
        dishList.some(
          (dish) => dish.available && dish.category === prev
        )
          ? prev
          : "all"
      );
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载家庭小馆数据失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    loadAll();
  }, [loadAll]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const refresh = useCallback(() => {
    loadAll(true);
  }, [loadAll]);

  useDataChangeListener("menu", refresh);

  // 安卓返回键：商家管理 → 点菜
  useBackHandler(() => {
    if (view === "manage") {
      setView("order");
      return true;
    }
    return false;
  });

  const cartItems = useMemo(() => {
    const result: MenuCartItem[] = [];
    cart.forEach((quantity, dishId) => {
      const dish = dishes.find((item) => item.id === dishId);
      if (dish) result.push({ dish, quantity });
    });
    return result;
  }, [cart, dishes]);

  const removeFromCart = useCallback((dishId: number) => {
    setCart((prev) => {
      if (!prev.has(dishId)) return prev;
      const next = new Map(prev);
      next.delete(dishId);
      return next;
    });
  }, []);

  const addToCart = (dishId: number) => {
    setCart((prev) => {
      const next = new Map(prev);
      const current = next.get(dishId) ?? 0;
      next.set(dishId, Math.min(99, current + 1));
      return next;
    });
  };

  const setQuantity = (dishId: number, quantity: number) => {
    setCart((prev) => {
      const next = new Map(prev);
      if (quantity <= 0) next.delete(dishId);
      else next.set(dishId, Math.min(99, quantity));
      return next;
    });
  };

  const openCreateDish = () => {
    setEditingDish(null);
    setDishDialogOpen(true);
  };

  const openEditDish = (dish: DishData) => {
    setEditingDish(dish);
    setDishDialogOpen(true);
  };

  const handleDishSaved = (saved: DishData, created: boolean) => {
    setDishes((prev) =>
      created
        ? [...prev, saved]
        : prev.map((dish) => (dish.id === saved.id ? saved : dish))
    );
    if (!saved.available) removeFromCart(saved.id);
    showToast(
      created
        ? `已把「${saved.name}」加入菜单库`
        : `已更新「${saved.name}」`
    );
    emitDataChange("menu");
  };

  const toggleDishAvailable = async (dish: DishData) => {
    if (togglingDishId !== null) return;
    try {
      setTogglingDishId(dish.id);
      const saved = await updateDish(dish.id, { available: !dish.available });
      setDishes((prev) =>
        prev.map((item) => (item.id === saved.id ? saved : item))
      );
      if (!saved.available) removeFromCart(saved.id);
      showToast(saved.available ? `已上架「${saved.name}」` : `已下架「${saved.name}」`);
      emitDataChange("menu");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "切换上下架失败，请重试", "error", 4000);
    } finally {
      setTogglingDishId(null);
    }
  };

  const handleDeleteDish = async () => {
    if (!deletingDish) return;
    try {
      setDeleting(true);
      await deleteDish(deletingDish.id);
      setDishes((prev) => prev.filter((dish) => dish.id !== deletingDish.id));
      removeFromCart(deletingDish.id);
      showToast(`已从菜单库删除「${deletingDish.name}」`);
      setDeletingDish(null);
      emitDataChange("menu");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "删除菜品失败，请重试", "error", 4000);
    } finally {
      setDeleting(false);
    }
  };

  const handleOrderCreated = (order: MenuOrderData) => {
    setCart(new Map());
    showToast("下单成功，可在「菜单记录」里查看");
    setOrders((prev) => [order, ...prev]);
    emitDataChange("menu");
  };

  /** 把「今天吃什么」推荐的菜品加入购物车（与已有购物车合并，每道 +1） */
  const addRecommendedToCart = (dishIds: number[]) => {
    const availableIds = new Set(
      dishes.filter((dish) => dish.available).map((dish) => dish.id)
    );
    const ids = dishIds.filter((id) => availableIds.has(id));
    if (ids.length === 0) return;
    setCart((prev) => {
      const next = new Map(prev);
      for (const id of ids) {
        const current = next.get(id) ?? 0;
        next.set(id, Math.min(99, current + 1));
      }
      return next;
    });
  };

  /** 按推荐直接下单（不清空购物车里已有的菜） */
  const handleRecommendedOrdered = (order: MenuOrderData) => {
    setOrders((prev) => [order, ...prev]);
    showToast("已按推荐下单，可在「菜单记录」里查看");
    emitDataChange("menu");
  };

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      {error && (
        <div className="flex shrink-0 items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2">
          <p className="flex-1 text-xs text-destructive">{error}</p>
          <button
            onClick={() => setError("")}
            className="text-destructive/50 transition-colors hover:text-destructive"
            aria-label="关闭错误提示"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      <div className="min-h-0 flex-1">
        {view === "order" ? (
          <OrderingView
            dishes={dishes}
            orders={orders}
            members={members}
            cart={cart}
            search={search}
            onSearchChange={setSearch}
            category={category}
            onCategoryChange={setCategory}
            onAdd={addToCart}
            onQuantityChange={setQuantity}
            onClearCart={() => setCart(new Map())}
            onCheckout={() => setOrderDialogOpen(true)}
            onOpenOrder={setDetailOrderId}
            onOpenMerchant={() => setView("manage")}
            onRecommend={() => setRecommendOpen(true)}
          />
        ) : (
          <MerchantPanel
            dishes={dishes}
            orders={orders}
            members={members}
            refreshing={refreshing}
            togglingDishId={togglingDishId}
            onBack={() => setView("order")}
            onRefresh={refresh}
            onCreateDish={openCreateDish}
            onEditDish={openEditDish}
            onDeleteDish={setDeletingDish}
            onToggleAvailable={toggleDishAvailable}
            onOpenOrder={setDetailOrderId}
          />
        )}
      </div>

      {/* 弹窗 */}
      <DishDialog
        open={dishDialogOpen}
        dish={editingDish}
        onClose={() => {
          setDishDialogOpen(false);
          setEditingDish(null);
        }}
        onSaved={handleDishSaved}
      />

      <OrderCreateDialog
        open={orderDialogOpen}
        items={cartItems}
        onClose={() => setOrderDialogOpen(false)}
        onCreated={handleOrderCreated}
      />

      <RecommendDialog
        open={recommendOpen}
        onClose={() => setRecommendOpen(false)}
        onAddToCart={addRecommendedToCart}
        onOrdered={handleRecommendedOrdered}
      />

      <OrderDetailDialog
        open={detailOrderId !== null}
        orderId={detailOrderId}
        dishes={dishes}
        members={members}
        onClose={() => setDetailOrderId(null)}
        onChanged={refresh}
      />

      <ConfirmDialog
        open={deletingDish !== null}
        onClose={() => setDeletingDish(null)}
        onConfirm={handleDeleteDish}
        variant="danger"
        title="删除菜品"
        message={`确定从菜单库删除「${deletingDish?.name ?? ""}」吗？已经生成的菜单会保留菜品快照。`}
        confirmLabel="删除"
        loading={deleting}
      />
    </div>
  );
}
