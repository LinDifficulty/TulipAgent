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
import { WishDialog, WISH_STATUSES } from "./wish-dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ShareInfoSection } from "@/components/ui/share-info-section";

type CategoryFilter = "all" | "wish" | "gift";
type StatusFilter = "all" | "wanted" | "planned" | "received";

const CATEGORY_FILTERS: { key: CategoryFilter; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "wish", label: "🌠 心愿" },
  { key: "gift", label: "🎁 礼物" },
];

const STATUS_FILTERS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "全部状态" },
  { key: "wanted", label: "想要" },
  { key: "planned", label: "已准备" },
  { key: "received", label: "已实现" },
];

const STATUS_STYLES: Record<string, string> = {
  wanted:
    "bg-rose-100 text-rose-600 border-rose-200 dark:bg-rose-900/30 dark:text-rose-300 dark:border-rose-800/30",
  planned:
    "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:border-amber-800/30",
  received:
    "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-300 dark:border-emerald-800/30",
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

  const filteredItems = items.filter((item) => {
    if (categoryFilter !== "all" && item.category !== categoryFilter) return false;
    if (statusFilter !== "all" && item.status !== statusFilter) return false;
    return true;
  });

  const wantedCount = items.filter((i) => i.status === "wanted").length;
  const plannedCount = items.filter((i) => i.status === "planned").length;
  const receivedCount = items.filter((i) => i.status === "received").length;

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
          <p className="text-[11px] text-muted-foreground/70 mb-3 -mt-1">
            记录想要的心愿和礼物 · 默认只有自己可见，也可以指定共享给部分成员
          </p>

          {/* 分类筛选 */}
          <div className="flex gap-1.5 mb-2 p-1 bg-muted/50 rounded-lg">
            {CATEGORY_FILTERS.map(({ key, label }) => (
              <button
                key={key}
                onClick={() => setCategoryFilter(key)}
                className={`flex-1 px-3 py-1.5 rounded-md text-xs font-medium transition-all duration-200 ${
                  categoryFilter === key
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* 状态筛选 */}
          <div className="flex gap-1.5 mb-4 flex-wrap">
            {STATUS_FILTERS.map(({ key, label }) => (
              <button
                key={key}
                onClick={() => setStatusFilter(key)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-all duration-200 ${
                  statusFilter === key
                    ? "bg-primary/10 text-primary border-primary/30 dark:bg-primary/20"
                    : "bg-background text-muted-foreground border-border hover:border-primary/40"
                }`}
              >
                {label}
                {key === "wanted" && wantedCount > 0 && ` ${wantedCount}`}
                {key === "planned" && plannedCount > 0 && ` ${plannedCount}`}
                {key === "received" && receivedCount > 0 && ` ${receivedCount}`}
              </button>
            ))}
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
            </div>
          ) : (
            <div className="space-y-1.5">
              {filteredItems.map((item, i) => (
                <div
                  key={item.id}
                  className="group flex items-center gap-3 p-3.5 rounded-lg border border-border/50 bg-background transition-all duration-200 animate-fade-in-up hover:bg-muted/40 cursor-pointer"
                  style={{ animationDelay: `${Math.min(i, 8) * 40}ms` }}
                  onClick={() => setDetailItem(item)}
                >
                  <div className="shrink-0 w-9 h-9 rounded-lg bg-pink-50 dark:bg-pink-950/30 flex items-center justify-center text-base">
                    {item.category === "gift" ? "🎁" : "🌠"}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <p
                        className={`font-medium text-[13px] truncate text-render-optimized ${
                          item.status === "received"
                            ? "text-muted-foreground line-through"
                            : "text-foreground"
                        }`}
                      >
                        {item.title}
                      </p>
                      {formatPrice(item.price) && (
                        <span className="shrink-0 text-[11px] font-semibold text-pink-600 dark:text-pink-400">
                          {formatPrice(item.price)}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-2 flex-wrap mt-1">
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
                  {/* 状态胶囊：点击切换下一个状态 */}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleStatusChange(item, nextStatus(item.status));
                    }}
                    disabled={busyStatusIds.has(item.id)}
                    title="点击切换状态"
                    className={`shrink-0 inline-flex items-center text-[10px] font-medium px-2 py-1 rounded-full border transition-all duration-200 active:scale-95 disabled:opacity-50 ${
                      STATUS_STYLES[item.status] || STATUS_STYLES.wanted
                    }`}
                  >
                    {statusLabel(item.status)}
                  </button>
                  {canModify(item) && (
                    <>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="shrink-0 h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-primary/10 hover:text-primary"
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
                        className="shrink-0 h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteId(item.id);
                        }}
                        aria-label="删除愿望"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </>
                  )}
                </div>
              ))}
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
            <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 max-h-[85vh] overflow-y-auto animate-fade-in-up">
              <div className="flex items-center justify-between px-5 py-4 border-b border-border sticky top-0 bg-background z-10">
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
                  className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="p-5 space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <p
                    className={`text-base font-semibold ${
                      detailItem.status === "received"
                        ? "text-muted-foreground line-through"
                        : "text-foreground"
                    }`}
                  >
                    {detailItem.title}
                  </p>
                  {formatPrice(detailItem.price) && (
                    <span className="shrink-0 text-sm font-semibold text-pink-600 dark:text-pink-400">
                      {formatPrice(detailItem.price)}
                    </span>
                  )}
                </div>

                {detailItem.description && (
                  <p className="text-sm text-foreground/80 leading-relaxed whitespace-pre-wrap">
                    {detailItem.description}
                  </p>
                )}

                {detailItem.url && (
                  <a
                    href={detailItem.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-primary hover:underline break-all"
                  >
                    <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                    {detailItem.url}
                  </a>
                )}

                <div>
                  <p className="text-[11px] text-muted-foreground/60 mb-1.5">
                    标记状态
                  </p>
                  <div className="flex gap-1.5">
                    {WISH_STATUSES.map((s) => (
                      <button
                        key={s.value}
                        onClick={() => handleStatusChange(detailItem, s.value)}
                        disabled={
                          busyStatusIds.has(detailItem.id) ||
                          detailItem.status === s.value
                        }
                        className={`flex-1 px-2 py-1.5 rounded-lg text-xs font-medium border transition-all duration-200 disabled:cursor-default ${
                          detailItem.status === s.value
                            ? STATUS_STYLES[s.value]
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
              <div className="flex items-center justify-end gap-2 px-5 py-3 border-t border-border sticky bottom-0 bg-background">
                {canModify(detailItem) && (
                  <>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-destructive hover:text-destructive hover:bg-destructive/10"
                      onClick={() => setConfirmDeleteId(detailItem.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5 mr-1" />
                      删除
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => openEdit(detailItem)}
                    >
                      <Pencil className="h-3.5 w-3.5 mr-1" />
                      编辑
                    </Button>
                  </>
                )}
                <Button variant="ghost" size="sm" onClick={() => setDetailItem(null)}>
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
