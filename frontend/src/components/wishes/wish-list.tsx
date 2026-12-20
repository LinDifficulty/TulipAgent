"use client";

import { useState, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  Sparkles,
  Plus,
  Pencil,
  Trash2,
  X,
  ExternalLink,
  Gift,
  Heart,
  Clock,
  CheckCircle2,
  LayoutGrid,
  type LucideIcon,
} from "lucide-react";
import {
  getWishes,
  deleteWish,
  updateWishStatus,
  WishItemData,
} from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { showToast } from "@/lib/toast";
import {
  WishDialog,
  WISH_STATUSES,
  WISH_STATUS_STYLES,
} from "./wish-dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ShareInfoSection } from "@/components/ui/share-info-section";

type CategoryFilter = "all" | "wish" | "gift";
type StatusFilter = "all" | "wanted" | "planned" | "received";

const CATEGORY_FILTERS: {
  key: CategoryFilter;
  label: string;
  icon: LucideIcon;
}[] = [
  { key: "all", label: "全部", icon: LayoutGrid },
  { key: "wish", label: "心愿", icon: Sparkles },
  { key: "gift", label: "礼物", icon: Gift },
];

const STATUS_FILTERS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "全部状态" },
  { key: "wanted", label: "想要" },
  { key: "planned", label: "已准备" },
  { key: "received", label: "已实现" },
];

const STATUS_ICONS: Partial<Record<string, LucideIcon>> = {
  wanted: Heart,
  planned: Clock,
  received: CheckCircle2,
};

const STATUS_ORDER = ["wanted", "planned", "received"] as const;

function statusLabel(value: string): string {
  return WISH_STATUSES.find((s) => s.value === value)?.label || value;
}

function nextStatus(value: string): string {
  const index = STATUS_ORDER.indexOf(value as (typeof STATUS_ORDER)[number]);
  if (index < 0) return "wanted";
  return STATUS_ORDER[(index + 1) % STATUS_ORDER.length];
}

function formatPrice(price?: number | null): string {
  if (price === null || price === undefined) return "";
  return `¥${Number(price).toLocaleString("zh-CN", {
    minimumFractionDigits: Number.isInteger(price) ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
}

export function WishList() {
  const { account, isAdmin } = useAuth();
  const [items, setItems] = useState<WishItemData[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<WishItemData | null>(null);
  const [detailItem, setDetailItem] = useState<WishItemData | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [busyStatusIds, setBusyStatusIds] = useState<Set<number>>(new Set());

  const loadItems = useCallback(async () => {
    try {
      setLoading(true);
      setLoadError("");
      const data = await getWishes();
      setItems(data);
    } catch (error) {
      console.error("加载愿望清单失败:", error);
      setLoadError("加载愿望清单失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, []);

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    loadItems();
  }, [loadItems]);
  /* eslint-enable react-hooks/set-state-in-effect */

  useDataChangeListener("wishes", loadItems);

  const canModify = (item: WishItemData): boolean =>
    isAdmin || String(account?.id) === String(item.created_by);

  // 分类与状态计数互相联动：分类标签显示当前状态下的数量，状态标签显示当前分类下的数量
  const statusMatchedItems = items.filter(
    (item) => statusFilter === "all" || item.status === statusFilter
  );
  const categoryCounts: Record<CategoryFilter, number> = {
    all: statusMatchedItems.length,
    wish: statusMatchedItems.filter((item) => item.category === "wish").length,
    gift: statusMatchedItems.filter((item) => item.category === "gift").length,
  };

  const categoryFilteredItems = items.filter(
    (item) => categoryFilter === "all" || item.category === categoryFilter
  );
  const statusCounts: Record<Exclude<StatusFilter, "all">, number> = {
    wanted: categoryFilteredItems.filter((item) => item.status === "wanted").length,
    planned: categoryFilteredItems.filter((item) => item.status === "planned").length,
    received: categoryFilteredItems.filter((item) => item.status === "received").length,
  };

  const filteredItems = categoryFilteredItems.filter(
    (item) => statusFilter === "all" || item.status === statusFilter
  );
  const hasActiveFilter = categoryFilter !== "all" || statusFilter !== "all";
  const resetFilters = () => {
    setCategoryFilter("all");
    setStatusFilter("all");
  };

  const handleStatusChange = async (item: WishItemData, status: string) => {
    if (item.status === status || busyStatusIds.has(item.id)) return;
    setBusyStatusIds((prev) => new Set(prev).add(item.id));
    try {
      const updated = await updateWishStatus(item.id, status);
      setItems((prev) => prev.map((it) => (it.id === updated.id ? updated : it)));
      setDetailItem((prev) => (prev && prev.id === updated.id ? updated : prev));
      showToast(`已标记为「${statusLabel(status)}」`);
      emitDataChange("wishes");
    } catch (error) {
      showToast(
        error instanceof Error && error.message ? error.message : "更新状态失败",
        "error"
      );
    } finally {
      setBusyStatusIds((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setDeleting(true);
    try {
      await deleteWish(id);
      setItems((prev) => prev.filter((item) => item.id !== id));
      setDetailItem((prev) => (prev && prev.id === id ? null : prev));
      setConfirmDeleteId(null);
      showToast("已删除");
      emitDataChange("wishes");
    } catch (error) {
      showToast(
        error instanceof Error && error.message ? error.message : "删除失败，请重试",
        "error"
      );
    } finally {
      setDeleting(false);
    }
  };

  const handleCreated = (item: WishItemData) => {
    setItems((prev) => [item, ...prev]);
    showToast("已添加愿望");
    emitDataChange("wishes");
  };

  const handleUpdated = (item: WishItemData) => {
    setItems((prev) => prev.map((it) => (it.id === item.id ? item : it)));
    setDetailItem((prev) => (prev && prev.id === item.id ? item : prev));
    showToast("已保存");
    emitDataChange("wishes");
  };

  const openEdit = (item: WishItemData) => {
    setDetailItem(null);
    setEditingItem(item);
  };

  const openCreate = () => {
    setEditingItem(null);
    setDialogOpen(true);
  };

  return (
    <>
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold text-render-optimized">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-pink-100 dark:bg-pink-900/40">
              <Sparkles className="h-4 w-4 text-pink-600 dark:text-pink-400" />
            </div>
            愿望清单
          </CardTitle>
          <Button
            size="sm"
            onClick={openCreate}
            className="h-8 rounded-lg text-xs font-medium px-3 gap-1"
          >
            <Plus className="h-3.5 w-3.5" />
            添加
          </Button>
        </CardHeader>
        <CardContent>
          {/* 分类筛选（与购物清单等模块一致的分段标签栏） */}
          <div className="flex gap-1.5 mb-2 p-1 bg-muted/50 rounded-lg">
            {CATEGORY_FILTERS.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                type="button"
                onClick={() => setCategoryFilter(key)}
                aria-pressed={categoryFilter === key}
                className={`flex-1 flex items-center justify-center gap-1 px-1.5 min-[360px]:px-2 py-2 rounded-md text-sm font-medium whitespace-nowrap transition-all duration-200 ${
                  categoryFilter === key
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon className="hidden min-[360px]:block h-3.5 w-3.5 shrink-0" />
                {label}
                {categoryCounts[key] > 0 && (
                  <span className="inline-flex items-center justify-center min-w-[18px] h-[18px] rounded-full bg-pink-100 dark:bg-pink-900/40 text-[10px] font-semibold text-pink-600 dark:text-pink-400 px-1">
                    {categoryCounts[key]}
                  </span>
                )}
              </button>
            ))}
          </div>

          {/* 状态筛选：单行横向滚动，避免窄屏换行占高 */}
          <div className="flex gap-1.5 mb-4 overflow-x-auto scrollbar-hide -mx-1 px-1">
            {STATUS_FILTERS.map(({ key, label }) => {
              const count =
                key === "all" ? categoryFilteredItems.length : statusCounts[key];
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setStatusFilter(key)}
                  aria-pressed={statusFilter === key}
                  className={`shrink-0 whitespace-nowrap px-3 py-1.5 rounded-full text-xs font-medium border transition-all duration-200 ${
                    statusFilter === key
                      ? "bg-primary/10 text-primary border-primary/30 dark:bg-primary/20"
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}
                >
                  {label}
                  {count > 0 && ` ${count}`}
                </button>
              );
            })}
          </div>

          {loading ? (
            <div className="space-y-2.5">
              {[1, 2].map((i) => (
                <div key={i} className="h-16 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : loadError ? (
            <div className="text-center py-6">
              <p className="text-sm text-destructive">{loadError}</p>
              <Button
                variant="ghost"
                size="sm"
                className="mt-2"
                onClick={loadItems}
              >
                重试
              </Button>
            </div>
          ) : filteredItems.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <Sparkles className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">
                {items.length === 0 ? "愿望清单还是空的" : "没有符合筛选条件的愿望"}
              </p>
              <p className="text-muted-foreground/60 text-xs mt-1">
                {items.length === 0
                  ? "点击「添加」记下想要的礼物或心愿，默认只有自己可见 ✨"
                  : "换个筛选条件试试"}
              </p>
              {items.length > 0 && hasActiveFilter && (
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-3 h-8 rounded-lg text-xs"
                  onClick={resetFilters}
                >
                  重置筛选
                </Button>
              )}
            </div>
          ) : (
            <div className="space-y-1.5">
              {filteredItems.map((item, i) => {
                const next = nextStatus(item.status);
                const StatusIcon = STATUS_ICONS[item.status] || Heart;
                const statusStyle =
                  WISH_STATUS_STYLES[item.status] || WISH_STATUS_STYLES.wanted;
                return (
                  <div
                    key={item.id}
                    className="group flex items-center justify-between gap-2 p-3.5 rounded-lg border border-border/50 bg-background transition-all duration-200 animate-fade-in-up hover:bg-muted/40 cursor-pointer"
                    style={{ animationDelay: `${Math.min(i, 8) * 40}ms` }}
                    onClick={() => setDetailItem(item)}
                  >
                    {/* 左侧 44px 状态切换按钮：点击切换下一个状态 */}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleStatusChange(item, next);
                      }}
                      disabled={busyStatusIds.has(item.id)}
                      title="点击切换状态"
                      aria-label={`当前状态：${statusLabel(item.status)}，点击标记为${statusLabel(next)}`}
                      className="shrink-0 p-2 -m-2 min-w-[44px] min-h-[44px] flex items-center justify-center group/status disabled:opacity-50"
                    >
                      <span
                        className={`flex h-9 w-9 items-center justify-center rounded-full border-2 transition-all duration-200 group-hover/status:scale-105 group-active/status:scale-95 ${statusStyle}`}
                      >
                        <StatusIcon className="h-4 w-4" />
                      </span>
                    </button>

                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span
                          className="shrink-0 text-[13px] leading-none"
                          aria-hidden="true"
                        >
                          {item.category === "gift" ? "🎁" : "🌠"}
                        </span>
                        <p
                          className={`font-medium text-[13px] truncate text-render-optimized ${
                            item.status === "received"
                              ? "text-muted-foreground line-through"
                              : "text-foreground"
                          }`}
                        >
                          {item.title}
                        </p>
                      </div>
                      <div className="flex items-center gap-1.5 flex-wrap mt-1">
                        <span
                          className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${statusStyle}`}
                        >
                          {statusLabel(item.status)}
                        </span>
                        {formatPrice(item.price) && (
                          <span className="shrink-0 text-[11px] font-semibold text-pink-600 dark:text-pink-400 tabular-nums">
                            {formatPrice(item.price)}
                          </span>
                        )}
                        {item.description && (
                          <span className="text-[10px] text-muted-foreground/60 truncate max-w-[160px]">
                            {item.description}
                          </span>
                        )}
                        {item.scope === "personal" || item.shared_with.length === 0 ? (
                          <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full border bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-700/50">
                            不共享
                          </span>
                        ) : (
                          <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full border bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-300 dark:border-emerald-800/30">
                            共享给 {item.shared_with.length} 人
                          </span>
                        )}
                      </div>
                    </div>

                    {canModify(item) && (
                      <div className="flex items-center shrink-0 gap-0.5">
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-primary/10 hover:text-primary"
                          onClick={(e) => {
                            e.stopPropagation();
                            openEdit(item);
                          }}
                          aria-label="编辑愿望"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDeleteId(item.id);
                          }}
                          aria-label="删除愿望"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 创建对话框 */}
      <WishDialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        onCreated={handleCreated}
      />

      {/* 编辑对话框 */}
      <WishDialog
        open={!!editingItem}
        onClose={() => setEditingItem(null)}
        onUpdated={handleUpdated}
        editItem={editingItem}
      />

      {/* 删除确认 */}
      <ConfirmDialog
        open={confirmDeleteId !== null}
        onClose={() => {
          if (!deleting) setConfirmDeleteId(null);
        }}
        onConfirm={handleConfirmDelete}
        variant="danger"
        title="删除愿望"
        message="确定删除这条愿望 / 礼物吗？删除后无法恢复。"
        loading={deleting}
      />

      {/* 详情弹窗 */}
      {detailItem &&
        createPortal(
          <div className="fixed inset-0 z-50 flex items-center justify-center">
            <div
              className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
              onClick={() => setDetailItem(null)}
            />
            <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 max-h-[85dvh] flex flex-col overflow-hidden animate-fade-in-up">
              <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0 bg-background">
                <div className="flex items-center gap-2.5">
                  <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-pink-100 dark:bg-pink-900/40">
                    {detailItem.category === "gift" ? (
                      <Gift className="h-4 w-4 text-pink-600 dark:text-pink-400" />
                    ) : (
                      <Heart className="h-4 w-4 text-pink-600 dark:text-pink-400" />
                    )}
                  </div>
                  <h2 className="text-base font-semibold text-foreground">
                    愿望详情
                  </h2>
                </div>
                <button
                  onClick={() => setDetailItem(null)}
                  aria-label="关闭"
                  className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="p-5 space-y-4 flex-1 overflow-y-auto scroll-container">
                <div>
                  <p
                    className={`text-sm font-semibold ${
                      detailItem.status === "received"
                        ? "text-muted-foreground line-through"
                        : "text-foreground"
                    }`}
                  >
                    {detailItem.title}
                  </p>
                </div>

                {detailItem.description && (
                  <div className="pt-1">
                    <p className="text-[11px] text-muted-foreground/60 mb-1">
                      备注
                    </p>
                    <p className="text-sm text-foreground/80 leading-relaxed whitespace-pre-wrap">
                      {detailItem.description}
                    </p>
                  </div>
                )}

                <div className="space-y-2 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">
                      分类
                    </span>
                    <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-pink-100 text-pink-700 dark:bg-pink-900/30 dark:text-pink-300">
                      {detailItem.category === "gift" ? "🎁 礼物" : "🌠 心愿"}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground/60 w-14 shrink-0">
                      状态
                    </span>
                    <span
                      className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${
                        WISH_STATUS_STYLES[detailItem.status] ||
                        WISH_STATUS_STYLES.wanted
                      }`}
                    >
                      {statusLabel(detailItem.status)}
                    </span>
                  </div>
                  {formatPrice(detailItem.price) && (
                    <div className="flex items-center gap-2">
                      <span className="text-muted-foreground/60 w-14 shrink-0">
                        价格
                      </span>
                      <span className="text-foreground font-medium tabular-nums">
                        {formatPrice(detailItem.price)}
                      </span>
                    </div>
                  )}
                  {detailItem.url && (
                    <div className="flex items-start gap-2">
                      <span className="text-muted-foreground/60 w-14 shrink-0 pt-0.5">
                        链接
                      </span>
                      <a
                        href={detailItem.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-start gap-1.5 text-xs font-medium text-primary hover:underline break-all min-w-0"
                      >
                        <ExternalLink className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                        <span className="break-all">{detailItem.url}</span>
                      </a>
                    </div>
                  )}
                </div>

                <div>
                  <p className="text-[11px] text-muted-foreground/60 mb-1.5">
                    标记状态
                  </p>
                  <div className="flex gap-1.5">
                    {WISH_STATUSES.map((s) => (
                      <button
                        key={s.value}
                        type="button"
                        onClick={() => handleStatusChange(detailItem, s.value)}
                        disabled={busyStatusIds.has(detailItem.id)}
                        aria-pressed={detailItem.status === s.value}
                        className={`flex-1 px-2 py-2 rounded-lg text-xs font-medium border transition-all duration-200 active:scale-95 disabled:cursor-default ${
                          detailItem.status === s.value
                            ? WISH_STATUS_STYLES[s.value]
                            : "bg-background text-muted-foreground border-border hover:border-primary/40"
                        }`}
                      >
                        {s.label}
                      </button>
                    ))}
                  </div>
                </div>

                <ShareInfoSection
                  scope={
                    detailItem.scope === "shared" &&
                    detailItem.shared_with.length > 0
                      ? "shared"
                      : "personal"
                  }
                  sharedWith={detailItem.shared_with}
                  createdBy={detailItem.created_by}
                  createdAt={detailItem.created_at}
                  updatedAt={detailItem.updated_at || undefined}
                />
              </div>
              <div className="flex items-center justify-end gap-2 px-5 py-3 border-t border-border shrink-0 bg-background">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setDetailItem(null)}
                >
                  关闭
                </Button>
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  );
}
