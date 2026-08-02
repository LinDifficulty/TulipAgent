"use client";

import { useState, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Trash2, Plus, ShoppingCart, Pencil, ShoppingBag, Store, Globe, X, ChevronDown } from "lucide-react";
import { getShoppingItems, deleteShoppingItem, toggleShoppingItemPurchased, ShoppingItemData } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { ShoppingDialog } from "./shopping-dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ShareInfoSection } from "@/components/ui/share-info-section";

type CategoryTab = "online" | "offline";

const TAB_CONFIG: { key: CategoryTab; label: string; icon: typeof ShoppingBag }[] = [
  { key: "online", label: "网购", icon: Globe },
  { key: "offline", label: "线下", icon: Store },
];

export function ShoppingList() {
  const { account } = useAuth();
  const [items, setItems] = useState<ShoppingItemData[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<CategoryTab>("online");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<ShoppingItemData | null>(null);
  const [togglingIds, setTogglingIds] = useState<Set<number>>(new Set());
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [detailItem, setDetailItem] = useState<ShoppingItemData | null>(null);
  const [showPurchased, setShowPurchased] = useState(false);

  const loadItems = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getShoppingItems();
      setItems(data);
    } catch (error) {
      console.error("加载购物清单失败:", error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadItems();
  }, [loadItems]);

  // 监听其他组件实例的数据变更
  useDataChangeListener("shopping", loadItems);

  const filteredItems = items.filter((item) => item.category === activeTab);
  const unpurchasedItems = filteredItems.filter((item) => !item.purchased);
  const purchasedItems = filteredItems.filter((item) => item.purchased);

  const handleTogglePurchased = async (id: number) => {
    if (togglingIds.has(id)) return;
    setTogglingIds((prev) => new Set(prev).add(id));
    try {
      const updated = await toggleShoppingItemPurchased(id);
      setItems((prev) => prev.map((item) => (item.id === id ? updated : item)));
      emitDataChange("shopping");
    } catch (error) {
      console.error("切换购买状态失败:", error);
    } finally {
      setTogglingIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }
  };

  const handleDelete = async (id: number) => {
    setConfirmDeleteId(id);
  };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setConfirmDeleteId(null);
    try {
      await deleteShoppingItem(id);
      setItems((prev) => prev.filter((item) => item.id !== id));
      emitDataChange("shopping");
    } catch (error) {
      console.error("删除失败:", error);
    }
  };

  const handleCreated = (item: ShoppingItemData) => {
    setItems((prev) => [...prev, item]);
    emitDataChange("shopping");
  };

  const handleUpdated = (item: ShoppingItemData) => {
    setItems((prev) => prev.map((t) => (t.id === item.id ? item : t)));
    emitDataChange("shopping");
  };

  const handleEdit = (item: ShoppingItemData) => {
    setEditingItem(item);
  };

  const onlineCount = items.filter((item) => item.category === "online" && !item.purchased).length;
  const offlineCount = items.filter((item) => item.category === "offline" && !item.purchased).length;

  return (
    <>
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold text-render-optimized">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-emerald-100 dark:bg-emerald-900/40">
              <ShoppingCart className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            </div>
            购物清单
          </CardTitle>
          <Button
            size="sm"
            onClick={() => setDialogOpen(true)}
            className="h-8 rounded-lg text-xs font-medium px-3 gap-1"
          >
            <Plus className="h-3.5 w-3.5" />
            添加
          </Button>
        </CardHeader>
        <CardContent>
          {/* 分类标签栏 */}
          <div className="flex gap-1.5 mb-4 p-1 bg-muted/50 rounded-lg">
            {TAB_CONFIG.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                onClick={() => setActiveTab(key)}
                className={`flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded-md text-sm font-medium transition-all duration-200 ${
                  activeTab === key
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
                {key === "online" && onlineCount > 0 && (
                  <span className="inline-flex items-center justify-center min-w-[18px] h-[18px] rounded-full bg-indigo-100 dark:bg-indigo-900/40 text-[10px] font-semibold text-indigo-600 dark:text-indigo-400 px-1">
                    {onlineCount}
                  </span>
                )}
                {key === "offline" && offlineCount > 0 && (
                  <span className="inline-flex items-center justify-center min-w-[18px] h-[18px] rounded-full bg-amber-100 dark:bg-amber-900/40 text-[10px] font-semibold text-amber-600 dark:text-amber-400 px-1">
                    {offlineCount}
                  </span>
                )}
              </button>
            ))}
          </div>

          {loading ? (
            <div className="space-y-2.5">
              {[1, 2].map((i) => (
                <div key={i} className="h-14 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : unpurchasedItems.length === 0 && purchasedItems.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <ShoppingCart className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">
                {activeTab === "online" ? "网购清单为空" : "线下清单为空"}
              </p>
              <p className="text-muted-foreground/60 text-xs mt-1">
                点击「添加」开始记录 ✨
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {/* 未购买项 */}
              {unpurchasedItems.length > 0 && (
                <div className="space-y-1.5">
                  {unpurchasedItems.map((item, i) => (
                    <div
                      key={item.id}
                      className="group flex items-center gap-3 p-3.5 rounded-lg border border-border/50 bg-background transition-all duration-200 animate-fade-in-up hover:bg-muted/40 cursor-pointer"
                      style={{ animationDelay: `${i * 50}ms` }}
                      onClick={() => setDetailItem(item)}
                    >
                      {/* 购买状态切换按钮 */}
                      <button
                        onClick={(e) => { e.stopPropagation(); item.id && handleTogglePurchased(item.id); }}
                        disabled={togglingIds.has(item.id!)}
                        className={`shrink-0 p-2 -m-2 min-w-[44px] min-h-[44px] flex items-center justify-center group/check ${
                          togglingIds.has(item.id!) ? "opacity-50" : ""
                        }`}
                        aria-label="标记为已购买"
                      >
                        <div className={`h-5 w-5 rounded-full border-2 transition-all duration-200 ${
                          togglingIds.has(item.id!)
                            ? "border-emerald-400 bg-emerald-400 scale-110"
                            : "border-muted-foreground/30 group-hover/check:border-emerald-400 group-hover/check:scale-110"
                        }`}>
                          {togglingIds.has(item.id!) && (
                            <svg className="h-full w-full text-white" viewBox="0 0 20 20" fill="currentColor">
                              <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                            </svg>
                          )}
                        </div>
                      </button>
                      <div className="flex-1 min-w-0">
                        <p className="font-medium text-[13px] truncate text-foreground text-render-optimized">
                          {item.name}
                        </p>
                        <div className="flex items-center gap-2 flex-wrap mt-1">
                          {item.notes && (
                            <span className="text-[10px] text-muted-foreground/60 truncate max-w-[120px]">
                              {item.notes}
                            </span>
                          )}
                          <span
                            className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${
                              item.scope === "personal"
                                ? "bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-600"
                                : (item.shared_with && item.shared_with.length > 0)
                                ? "bg-emerald-100 text-emerald-600 border-emerald-300 dark:bg-emerald-900/30 dark:text-emerald-400 dark:border-emerald-700"
                                : "bg-blue-100 text-blue-600 border-blue-300 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700"
                            }`}
                          >
                            {item.scope === "personal" ? "个人" : (item.shared_with && item.shared_with.length > 0) ? "指定共享" : "组内共享"}
                          </span>
                        </div>
                      </div>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="shrink-0 h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-primary/10 hover:text-primary"
                        onClick={(e) => { e.stopPropagation(); handleEdit(item); }}
                        aria-label="编辑购物项"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="shrink-0 h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                        onClick={(e) => { e.stopPropagation(); item.id && handleDelete(item.id); }}
                        aria-label="删除购物项"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  ))}
                </div>
              )}

              {/* 已购买项 - 可折叠 */}
              {purchasedItems.length > 0 && (
                <div className="space-y-1.5">
                  <button
                    onClick={() => setShowPurchased((prev) => !prev)}
                    className="flex items-center gap-2 w-full text-[11px] font-medium text-muted-foreground/60 px-1 py-1.5 rounded-md hover:bg-muted/40 hover:text-muted-foreground transition-colors duration-200"
                  >
                    <span>已购买 ({purchasedItems.length})</span>
                    <ChevronDown
                      className={`h-3 w-3 ml-auto transition-transform duration-200 ${
                        showPurchased ? "rotate-180" : ""
                      }`}
                    />
                  </button>
                  {showPurchased && (
                    <div className="space-y-1">
                      {purchasedItems.map((item, i) => (
                        <div
                          key={item.id}
                          className="group flex items-center gap-3 p-3 rounded-lg border border-border/30 bg-muted/20 transition-all duration-200 animate-fade-in-up opacity-70 hover:opacity-100 cursor-pointer"
                          style={{ animationDelay: `${i * 40}ms` }}
                          onClick={() => setDetailItem(item)}
                        >
                          {/* 已购买勾选标记 */}
                          <button
                            onClick={(e) => { e.stopPropagation(); item.id && handleTogglePurchased(item.id); }}
                            disabled={togglingIds.has(item.id!)}
                            className={`shrink-0 p-2 -m-2 min-w-[44px] min-h-[44px] flex items-center justify-center ${
                              togglingIds.has(item.id!) ? "opacity-50" : ""
                            }`}
                            aria-label="取消购买标记"
                          >
                            <div className="h-5 w-5 rounded-full border-2 border-emerald-400 bg-emerald-400 flex items-center justify-center transition-all duration-200 group-hover:scale-110">
                              <svg className="h-3 w-3 text-white" viewBox="0 0 20 20" fill="currentColor">
                                <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                              </svg>
                            </div>
                          </button>
                          <div className="flex-1 min-w-0">
                            <p className="text-[13px] text-muted-foreground line-through truncate text-render-optimized">
                              {item.name}
                            </p>
                            <div className="flex items-center gap-2 flex-wrap mt-1" />
                          </div>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="shrink-0 h-7 w-7 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                            onClick={(e) => { e.stopPropagation(); item.id && handleDelete(item.id); }}
                            aria-label="删除购物项"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 创建对话框 */}
      <ShoppingDialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        onCreated={handleCreated}
      />

      {/* 编辑对话框 */}
      <ShoppingDialog
        open={!!editingItem}
        onClose={() => setEditingItem(null)}
        onUpdated={handleUpdated}
        editItem={editingItem}
      />

      {/* 删除确认 */}
      <ConfirmDialog
        open={confirmDeleteId !== null}
        onClose={() => setConfirmDeleteId(null)}
        onConfirm={handleConfirmDelete}
        variant="danger"
        title="删除购物项"
        message="确定删除这个购物项吗？"
      />

      {/* 购物项详情预览 */}
      {detailItem && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div
            className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
            onClick={() => setDetailItem(null)}
          />
          <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up">
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-emerald-100 dark:bg-emerald-900/40">
                  <ShoppingCart className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                </div>
                <h2 className="text-base font-semibold text-foreground">购物项详情</h2>
              </div>
              <button
                onClick={() => setDetailItem(null)}
                className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-4">
              {/* 名称 */}
              <div>
                <p className={`text-sm font-semibold ${detailItem.purchased ? "text-muted-foreground line-through" : "text-foreground"}`}>
                  {detailItem.name}
                </p>
              </div>

              {/* 备注 */}
              {detailItem.notes && (
                <div className="pt-1">
                  <p className="text-[11px] text-muted-foreground/60 mb-1">备注</p>
                  <p className="text-sm text-foreground/80 leading-relaxed whitespace-pre-wrap">
                    {detailItem.notes}
                  </p>
                </div>
              )}

              {/* 基本信息 */}
              <div className="space-y-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground/60 w-14 shrink-0">分类</span>
                  <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                    detailItem.category === "online"
                      ? "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300"
                      : "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"
                  }`}>
                    {detailItem.category === "online" ? "🛒 网购" : "🏪 线下"}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground/60 w-14 shrink-0">状态</span>
                  {detailItem.purchased ? (
                    <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                      已购买
                    </span>
                  ) : (
                    <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">
                      待购买
                    </span>
                  )}
                </div>
              </div>

              {/* 共享信息 */}
              <ShareInfoSection
                scope={detailItem.scope}
                sharedWith={detailItem.shared_with}
                createdBy={detailItem.created_by}
                createdAt={detailItem.created_at}
                updatedAt={detailItem.updated_at || undefined}
              />
            </div>
            <div className="flex justify-end px-5 py-3 border-t border-border">
              <Button variant="ghost" onClick={() => setDetailItem(null)}>关闭</Button>
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
}
