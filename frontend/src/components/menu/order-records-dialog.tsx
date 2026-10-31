"use client";

import { createPortal } from "react-dom";
import type { GroupMember, MenuOrderData } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import {
  formatOrderTime,
  memberName,
} from "./menu-constants";
import { ClipboardList, Utensils, X } from "lucide-react";

interface OrderRecordsDialogProps {
  open: boolean;
  orders: MenuOrderData[];
  members: GroupMember[];
  onClose: () => void;
  onOpenOrder: (orderId: number) => void;
}

/** 顾客端「菜单记录」：查看已经点过的菜单，点开可看详情 */
export function OrderRecordsDialog({
  open,
  orders,
  members,
  onClose,
  onOpenOrder,
}: OrderRecordsDialogProps) {
  const { account } = useAuth();

  if (!open) return null;

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={onClose}
      />

      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-lg mx-4 max-h-[85vh] flex flex-col animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex items-center justify-center w-8 h-8 shrink-0 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <ClipboardList className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div className="min-w-0">
              <h2 className="text-base font-semibold text-foreground">
                菜单记录
              </h2>
              <p className="text-[11px] text-muted-foreground">
                共 {orders.length} 张
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="h-8 w-8 shrink-0 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 space-y-2 scroll-container">
          {orders.length === 0 ? (
            <div className="text-center py-12">
              <div className="mx-auto mb-3 inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-muted">
                <Utensils className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-sm text-muted-foreground">还没有点过菜</p>
              <p className="mt-1 text-xs text-muted-foreground/60">
                在点菜页选好菜后点「去下单」，这里就能看到啦
              </p>
            </div>
          ) : (
            orders.map((order) => {
              return (
                <button
                  key={order.id}
                  type="button"
                  onClick={() => onOpenOrder(order.id)}
                  className="w-full rounded-xl border border-border/60 bg-background p-3.5 text-left transition-colors hover:border-orange-300 hover:bg-orange-50/40 dark:hover:border-orange-800 dark:hover:bg-orange-950/10"
                >
                  <p className="truncate text-sm font-semibold text-foreground">
                    {order.title}
                  </p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    {memberName(order.created_by, members, account)} 发起 ·{" "}
                    {formatOrderTime(order.created_at)}
                  </p>
                  {order.items.length > 0 ? (
                    <p className="mt-1.5 line-clamp-1 text-[11px] text-muted-foreground/70">
                      {order.items
                        .slice(0, 4)
                        .map((item) => `${item.dish_name}×${item.quantity}`)
                        .join("、")}
                      {order.items.length > 4 ? "…" : ""}
                    </p>
                  ) : (
                    <p className="mt-1.5 text-[11px] text-muted-foreground/50">
                      这张菜单还没有菜
                    </p>
                  )}
                  <div className="mt-1.5 flex items-center gap-3 text-[10px] text-muted-foreground/50">
                    <span>{order.dish_count} 道菜</span>
                    <span>共 {order.item_count} 份</span>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
