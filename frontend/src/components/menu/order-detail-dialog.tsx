"use client";

/* eslint-disable @next/next/no-img-element */

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  deleteMenuOrder,
  deleteMenuOrderItem,
  generateMenuShoppingList,
  getMenuOrder,
  menuFileUrl,
  updateMenuOrderItem,
  type DishData,
  type GroupMember,
  type MenuOrderData,
  type MenuOrderItemData,
} from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { emitDataChange } from "@/lib/data-events";
import { showToast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ImagePreview } from "@/components/ui/image-preview";
import { ShareInfoSection } from "@/components/ui/share-info-section";
import { QuantityStepper } from "./quantity-stepper";
import {
  CATEGORY_LABELS,
  CATEGORY_STYLES,
  formatOrderTime,
  memberName,
} from "./menu-constants";
import { AddDishesDialog } from "./add-dishes-dialog";
import { OrderEditDialog } from "./order-edit-dialog";
import {
  ClipboardList,
  Ellipsis,
  Loader2,
  PencilLine,
  Plus,
  ShoppingCart,
  Trash2,
  Utensils,
  X,
} from "lucide-react";

interface OrderDetailDialogProps {
  open: boolean;
  orderId: number | null;
  dishes: DishData[];
  members: GroupMember[];
  onClose: () => void;
  onChanged: () => void;
}

export function OrderDetailDialog({
  open,
  orderId,
  dishes,
  members,
  onClose,
  onChanged,
}: OrderDetailDialogProps) {
  const { account, isAdmin } = useAuth();
  const [order, setOrder] = useState<MenuOrderData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [itemBusy, setItemBusy] = useState<number | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open || !orderId) return;
    let cancelled = false;
    setOrder(null);
    setLoading(true);
    setError("");
    setBusy(null);
    setItemBusy(null);
    setAddOpen(false);
    setConfirmDelete(false);
    setMoreOpen(false);
    setEditOpen(false);

    getMenuOrder(orderId)
      .then((data) => {
        if (!cancelled) setOrder(data);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "加载菜单失败");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, orderId]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open || !orderId) return null;

  const isOwner = !!order && !!account && String(order.created_by) === String(account.id);
  const canModify = !!order && (isOwner || isAdmin);
  const canEditItem = (item: MenuOrderItemData) =>
    canModify || (!!account && String(item.created_by) === String(account.id));

  const handleDeleteOrder = async () => {
    if (!order) return;
    try {
      setBusy("delete");
      await deleteMenuOrder(order.id);
      setConfirmDelete(false);
      onChanged();
      onClose();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "删除菜单失败", "error", 4000);
      setBusy(null);
    }
  };

  const handleShopping = async () => {
    if (!order) return;
    try {
      setBusy("shopping");
      const result = await generateMenuShoppingList(order.id);
      const parts: string[] = [];
      if (result.created > 0) parts.push(`新增 ${result.created} 项`);
      if (result.skipped_existing > 0)
        parts.push(`${result.skipped_existing} 项已在购物清单`);
      if (result.items_without_ingredients > 0)
        parts.push(`${result.items_without_ingredients} 道菜还没填材料`);

      showToast(
        parts.length > 0
          ? `已处理购物清单：${parts.join("，")}`
          : "这张菜单里还没有可以生成购物清单的材料"
      );
      if (result.created > 0) emitDataChange("shopping");
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "生成购物清单失败，请重试",
        "error",
        4000
      );
    } finally {
      setBusy(null);
    }
  };

  const changeItemQuantity = async (
    item: MenuOrderItemData,
    next: number
  ) => {
    if (!order || itemBusy !== null || next < 1 || next > 99) return;
    try {
      setItemBusy(item.id);
      const updated = await updateMenuOrderItem(order.id, item.id, {
        quantity: next,
      });
      setOrder(updated);
      onChanged();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "修改数量失败", "error", 4000);
    } finally {
      setItemBusy(null);
    }
  };

  const removeItem = async (item: MenuOrderItemData) => {
    if (!order || itemBusy !== null) return;
    try {
      setItemBusy(item.id);
      const updated = await deleteMenuOrderItem(order.id, item.id);
      setOrder(updated);
      showToast(`已从菜单里去掉「${item.dish_name}」`);
      onChanged();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "移除菜品失败", "error", 4000);
    } finally {
      setItemBusy(null);
    }
  };

  const handleAdded = (updated: MenuOrderData) => {
    setOrder(updated);
    showToast("已把新点的菜加入菜单");
    onChanged();
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={() => {
          if (!busy) onClose();
        }}
      />

      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-lg mx-4 max-h-[90vh] flex flex-col animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex items-center justify-center w-8 h-8 shrink-0 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <ClipboardList className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div className="min-w-0">
              <h2 className="text-base font-semibold text-foreground truncate">
                {order?.title ?? "菜单详情"}
              </h2>
              <p className="text-[11px] text-muted-foreground">
                {order
                  ? `${order.dish_count} 道菜 · 共 ${order.item_count} 份`
                  : "正在加载..."}
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {canModify && (
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setMoreOpen((open) => !open)}
                  disabled={!!busy}
                  className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
                  aria-label="更多操作"
                  aria-expanded={moreOpen}
                >
                  <Ellipsis className="h-4 w-4" />
                </button>

                {moreOpen && (
                  <>
                    <button
                      type="button"
                      aria-label="关闭更多操作"
                      onClick={() => setMoreOpen(false)}
                      className="fixed inset-0 z-10 cursor-default"
                    />
                    <div
                      role="menu"
                      aria-label="更多操作"
                      className="absolute right-0 top-full z-20 mt-1 w-36 overflow-hidden rounded-lg border border-border bg-background py-1 shadow-lg animate-fade-in"
                    >
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setMoreOpen(false);
                          setEditOpen(true);
                        }}
                        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-foreground transition-colors hover:bg-muted"
                      >
                        <PencilLine className="h-3.5 w-3.5" />
                        编辑菜单
                      </button>
                      <div className="my-1 border-t border-border/60" />
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setMoreOpen(false);
                          setConfirmDelete(true);
                        }}
                        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-destructive transition-colors hover:bg-destructive/5"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        删除菜单
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}

            <button
              onClick={onClose}
              disabled={!!busy}
              className="h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:opacity-40"
              aria-label="关闭"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {loading ? (
            <div className="space-y-3">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-16 rounded-xl shimmer bg-muted/30" />
              ))}
            </div>
          ) : error ? (
            <div className="text-center py-10">
              <p className="text-sm text-destructive">{error}</p>
              <Button
                variant="outline"
                size="sm"
                className="mt-4"
                onClick={onClose}
              >
                关闭
              </Button>
            </div>
          ) : order ? (
            <>
              {/* 概要 */}
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] text-muted-foreground">
                  {memberName(order.created_by, members, account)} 发起 ·{" "}
                  {formatOrderTime(order.created_at)}
                </span>
              </div>

              {order.notes && (
                <div className="rounded-lg bg-amber-50 dark:bg-amber-950/20 border border-amber-200/60 dark:border-amber-900/30 px-3.5 py-2.5">
                  <p className="text-[11px] font-medium text-amber-700 dark:text-amber-400 mb-0.5">
                    整单备注
                  </p>
                  <p className="text-sm text-foreground/80 whitespace-pre-wrap leading-relaxed">
                    {order.notes}
                  </p>
                </div>
              )}

              {/* 菜单内容 */}
              {order.items.length === 0 ? (
                <div className="text-center py-8">
                  <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                    <Utensils className="h-7 w-7 text-muted-foreground/25" />
                  </div>
                  <p className="text-sm text-muted-foreground">
                    这张菜单还没有菜
                  </p>
                  <Button
                    size="sm"
                    className="mt-3 gap-1.5"
                    onClick={() => setAddOpen(true)}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    去点菜
                  </Button>
                </div>
              ) : (
                <div className="space-y-2">
                  {order.items.map((item) => {
                    const editable = canEditItem(item);
                    const ingredientText = item.ingredients
                      .map((ingredient) =>
                        ingredient.amount
                          ? `${ingredient.name} ${ingredient.amount}`
                          : ingredient.name
                      )
                      .join("、");

                    return (
                      <div
                        key={item.id}
                        className="flex items-start gap-3 p-3 rounded-xl border border-border/50 bg-background"
                      >
                        <div className="h-14 w-14 shrink-0 rounded-lg bg-muted overflow-hidden flex items-center justify-center">
                          {item.image_url ? (
                            <ImagePreview
                              src={menuFileUrl(item.image_url)}
                              alt={item.dish_name}
                              className="block h-full w-full cursor-zoom-in"
                            >
                              <img
                                src={menuFileUrl(item.image_url)}
                                alt={item.dish_name}
                                className="h-full w-full object-cover"
                              />
                            </ImagePreview>
                          ) : (
                            <Utensils className="h-5 w-5 text-muted-foreground/25" />
                          )}
                        </div>

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <p className="text-sm font-semibold text-foreground">
                              {item.dish_name}
                            </p>
                            <span
                              className={`text-[10px] px-1.5 py-0.5 rounded-full border ${
                                CATEGORY_STYLES[item.category] ??
                                CATEGORY_STYLES.other
                              }`}
                            >
                              {CATEGORY_LABELS[item.category] ?? "其他"}
                            </span>
                          </div>

                          {item.notes && (
                            <p className="text-[11px] text-amber-700 dark:text-amber-400 mt-1">
                              备注：{item.notes}
                            </p>
                          )}
                          {ingredientText && (
                            <p className="text-[11px] text-muted-foreground mt-0.5 line-clamp-2">
                              材料：{ingredientText}
                            </p>
                          )}
                          <p className="text-[10px] text-muted-foreground/50 mt-1">
                            {memberName(item.created_by, members, account)} 点
                          </p>
                        </div>

                        <div className="flex flex-col items-end gap-1.5 shrink-0">
                          {editable ? (
                            <QuantityStepper
                              value={item.quantity}
                              onChange={(next) =>
                                changeItemQuantity(item, next)
                              }
                              size="sm"
                              disabled={itemBusy === item.id}
                            />
                          ) : (
                            <span className="text-sm font-semibold text-foreground tabular-nums">
                              ×{item.quantity}
                            </span>
                          )}
                          {editable && (
                            <button
                              type="button"
                              onClick={() => removeItem(item)}
                              disabled={itemBusy === item.id}
                              className="text-[10px] text-muted-foreground/50 hover:text-destructive transition-colors disabled:opacity-40 inline-flex items-center gap-0.5"
                            >
                              <Trash2 className="h-3 w-3" />
                              去掉
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <ShareInfoSection
                scope={order.scope}
                sharedWith={order.shared_with}
                createdBy={order.created_by}
                createdAt={order.created_at}
                updatedAt={order.updated_at || undefined}
              />
            </>
          ) : null}
        </div>

        {/* Footer */}
        {order && !loading && !error && (
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-t border-border shrink-0">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setAddOpen(true)}
              disabled={!!busy}
              className="gap-1.5"
            >
              <Plus className="h-3.5 w-3.5" />
              继续点菜
            </Button>

            <Button
              variant="outline"
              size="sm"
              onClick={handleShopping}
              disabled={!!busy}
              className="gap-1.5"
            >
              {busy === "shopping" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <ShoppingCart className="h-3.5 w-3.5" />
              )}
              买食材
            </Button>
          </div>
        )}
      </div>
    </div>
  );

  return createPortal(
    <>
      {dialog}
      <AddDishesDialog
        open={addOpen}
        orderId={orderId}
        dishes={dishes}
        onClose={() => setAddOpen(false)}
        onAdded={handleAdded}
      />
      <OrderEditDialog
        open={editOpen}
        order={order}
        onClose={() => setEditOpen(false)}
        onSaved={(updated) => {
          setOrder(updated);
          showToast("菜单已更新");
          onChanged();
        }}
      />
      <ConfirmDialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        onConfirm={handleDeleteOrder}
        variant="danger"
        title="删除菜单"
        message={`确定删除「${order?.title ?? ""}」吗？删除后无法恢复。`}
        confirmLabel="删除"
        loading={busy === "delete"}
      />
    </>,
    document.body
  );
}
