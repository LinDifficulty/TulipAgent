"use client";

import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  Brain,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { showToast } from "@/lib/toast";
import { emitDataChange } from "@/lib/data-events";
import { useAuth } from "@/contexts/auth-context";
import {
  createMemory,
  deleteMemory,
  getMemories,
  updateMemory,
  type MemoryCategory,
  type MemoryData,
} from "@/lib/api";

/** 打开长期记忆管理界面时派发的窗口事件（UserMenu 入口） */
export const OPEN_MEMORY_MANAGER_EVENT = "tulip:open-memory-manager";

interface MemoryManagerDialogProps {
  open: boolean;
  onClose: () => void;
}

const CATEGORY_OPTIONS: {
  value: MemoryCategory;
  label: string;
  icon: string;
}[] = [
  { value: "user_fact", label: "用户信息", icon: "👤" },
  { value: "important_date", label: "重要日期", icon: "📅" },
  { value: "decision", label: "决定", icon: "📌" },
  { value: "habit", label: "习惯偏好", icon: "💡" },
];

function categoryMeta(value: string) {
  return (
    CATEGORY_OPTIONS.find((c) => c.value === value) || {
      value: value as MemoryCategory,
      label: value,
      icon: "🧠",
    }
  );
}

function formatDate(value?: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

function splitKeywords(keywords?: string | null): string[] {
  if (!keywords) return [];
  return keywords
    .split(/[,，、\s]+/)
    .map((k) => k.trim())
    .filter(Boolean);
}

export function MemoryManagerDialog({ open, onClose }: MemoryManagerDialogProps) {
  const { account, isAdmin } = useAuth();
  const [memories, setMemories] = useState<MemoryData[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<MemoryData | null>(null);
  const [formContent, setFormContent] = useState("");
  const [formCategory, setFormCategory] = useState<MemoryCategory>("user_fact");
  const [formKeywords, setFormKeywords] = useState("");
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);

  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadMemories = useCallback(async () => {
    try {
      setLoading(true);
      setLoadError("");
      const data = await getMemories({
        q: debouncedQuery.trim() || undefined,
        category: categoryFilter === "all" ? undefined : categoryFilter,
      });
      setMemories(data);
    } catch (error) {
      console.error("加载长期记忆失败:", error);
      setLoadError(
        error instanceof Error && error.message ? error.message : "加载长期记忆失败"
      );
    } finally {
      setLoading(false);
    }
  }, [debouncedQuery, categoryFilter]);

  // 打开时重置状态
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (open) {
      setSearchInput("");
      setDebouncedQuery("");
      setCategoryFilter("all");
      setFormOpen(false);
      setEditing(null);
      setFormError("");
    }
  }, [open]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 搜索防抖
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(searchInput);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;
    void loadMemories();
  }, [open, loadMemories]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open || typeof document === "undefined") return null;

  const canModify = (memory: MemoryData): boolean =>
    isAdmin || String(account?.id) === String(memory.account_id);

  const openCreateForm = () => {
    setEditing(null);
    setFormContent("");
    setFormCategory("user_fact");
    setFormKeywords("");
    setFormError("");
    setFormOpen(true);
  };

  const openEditForm = (memory: MemoryData) => {
    setEditing(memory);
    setFormContent(memory.content);
    setFormCategory(memory.category);
    setFormKeywords(memory.keywords || "");
    setFormError("");
    setFormOpen(true);
  };

  const closeForm = () => {
    if (saving) return;
    setFormOpen(false);
    setEditing(null);
    setFormError("");
  };

  const handleSave = async () => {
    const content = formContent.trim();
    if (!content) {
      setFormError("记忆内容不能为空");
      return;
    }
    const keywords = formKeywords.trim() || null;
    setSaving(true);
    setFormError("");
    try {
      if (editing) {
        await updateMemory(editing.id, {
          content,
          category: formCategory,
          keywords,
        });
        showToast("记忆已保存");
      } else {
        await createMemory({ content, category: formCategory, keywords });
        showToast("已添加记忆");
      }
      setFormOpen(false);
      setEditing(null);
      emitDataChange("memories");
      await loadMemories();
    } catch (error) {
      setFormError(
        error instanceof Error && error.message ? error.message : "保存失败，请重试"
      );
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setDeleting(true);
    try {
      await deleteMemory(id);
      setMemories((prev) => prev.filter((item) => item.id !== id));
      setConfirmDeleteId(null);
      if (editing?.id === id) {
        setFormOpen(false);
        setEditing(null);
      }
      showToast("已删除记忆");
      emitDataChange("memories");
    } catch (error) {
      showToast(
        error instanceof Error && error.message ? error.message : "删除失败，请重试",
        "error"
      );
    } finally {
      setDeleting(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={onClose}
      />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-xl w-[94vw] max-w-2xl mx-4 max-h-[86vh] flex flex-col overflow-hidden animate-fade-in-up">
        {/* 头部 */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-indigo-100 dark:bg-indigo-900/40">
              <Brain className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">长期记忆</h2>
              <p className="text-[11px] text-muted-foreground">
                AI 记住的关于你们的信息 · 共 {memories.length} 条可见
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 搜索 + 新增 */}
        <div className="px-5 pt-4 pb-3 space-y-2.5 shrink-0 border-b border-border/60">
          <div className="flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground/60" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="搜索记忆内容…"
                className="flex h-9 w-full rounded-lg border border-input bg-background pl-9 pr-3 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
              />
            </div>
            <Button
              size="sm"
              className="h-9 rounded-lg text-xs font-medium px-3 gap-1 shrink-0"
              onClick={openCreateForm}
              disabled={formOpen}
            >
              <Plus className="h-3.5 w-3.5" />
              新增记忆
            </Button>
          </div>
          <div className="flex gap-1.5 flex-wrap">
            <button
              onClick={() => setCategoryFilter("all")}
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-all duration-200 ${
                categoryFilter === "all"
                  ? "bg-primary/10 text-primary border-primary/30 dark:bg-primary/20"
                  : "bg-background text-muted-foreground border-border hover:border-primary/40"
              }`}
            >
              全部
            </button>
            {CATEGORY_OPTIONS.map((c) => (
              <button
                key={c.value}
                onClick={() => setCategoryFilter(c.value)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-all duration-200 ${
                  categoryFilter === c.value
                    ? "bg-primary/10 text-primary border-primary/30 dark:bg-primary/20"
                    : "bg-background text-muted-foreground border-border hover:border-primary/40"
                }`}
              >
                {c.icon} {c.label}
              </button>
            ))}
          </div>
        </div>

        {/* 列表 */}
        <div className="flex-1 overflow-y-auto p-4 space-y-2.5">
          {formOpen && (
            <div className="rounded-xl border border-primary/30 bg-primary/[0.04] dark:bg-primary/[0.08] p-4 space-y-3 animate-fade-in-up">
              <p className="text-xs font-semibold text-foreground">
                {editing ? "编辑记忆" : "新增记忆"}
              </p>
              <textarea
                value={formContent}
                onChange={(e) => setFormContent(e.target.value)}
                placeholder="例如：小塔喜欢喝美式咖啡，不加糖"
                rows={3}
                autoFocus
                className="flex w-full rounded-lg border border-input bg-background px-3 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none"
              />
              <div className="flex gap-1.5 flex-wrap">
                {CATEGORY_OPTIONS.map((c) => (
                  <button
                    key={c.value}
                    type="button"
                    onClick={() => setFormCategory(c.value)}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-all duration-200 ${
                      formCategory === c.value
                        ? "bg-primary/10 text-primary border-primary/30 dark:bg-primary/20"
                        : "bg-background text-muted-foreground border-border hover:border-primary/40"
                    }`}
                  >
                    {c.icon} {c.label}
                  </button>
                ))}
              </div>
              <input
                type="text"
                value={formKeywords}
                onChange={(e) => setFormKeywords(e.target.value)}
                placeholder="关键词（可选，用逗号分隔，例如：咖啡,偏好）"
                className="flex h-9 w-full rounded-lg border border-input bg-background px-3 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50"
              />
              {formError && (
                <p className="text-xs text-destructive font-medium">{formError}</p>
              )}
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={closeForm}
                  disabled={saving}
                >
                  取消
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={() => void handleSave()}
                  disabled={saving}
                >
                  {saving ? "保存中..." : "保存"}
                </Button>
              </div>
            </div>
          )}

          {loading && memories.length === 0 ? (
            <div className="space-y-2">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-20 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : loadError ? (
            <div className="text-center py-8">
              <p className="text-sm text-destructive">{loadError}</p>
              <Button
                variant="ghost"
                size="sm"
                className="mt-2"
                onClick={() => void loadMemories()}
              >
                重试
              </Button>
            </div>
          ) : memories.length === 0 ? (
            <div className="text-center py-10">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <Brain className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-sm text-muted-foreground">
                {debouncedQuery.trim() || categoryFilter !== "all"
                  ? "没有符合条件的记忆"
                  : "还没有长期记忆"}
              </p>
              <p className="text-xs text-muted-foreground/60 mt-1">
                聊天时让 AI 记住的事情，或者点击「新增记忆」手动添加
              </p>
            </div>
          ) : (
            memories.map((memory) => {
              const meta = categoryMeta(memory.category);
              const keywords = splitKeywords(memory.keywords);
              const editable = canModify(memory);
              return (
                <div
                  key={memory.id}
                  className="group rounded-lg border border-border/50 bg-background p-3.5 transition-all duration-200 hover:bg-muted/30"
                >
                  <div className="flex items-start gap-3">
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-foreground leading-relaxed whitespace-pre-wrap break-words">
                        {memory.content}
                      </p>
                      <div className="flex items-center gap-1.5 flex-wrap mt-2">
                        <span className="inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300">
                          {meta.icon} {meta.label}
                        </span>
                        {keywords.map((keyword) => (
                          <span
                            key={keyword}
                            className="inline-flex items-center text-[10px] px-1.5 py-0.5 rounded-full bg-muted text-muted-foreground"
                          >
                            #{keyword}
                          </span>
                        ))}
                        <span className="text-[10px] text-muted-foreground/50 ml-auto">
                          {formatDate(memory.created_at)}
                        </span>
                      </div>
                    </div>
                    {editable && (
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          onClick={() => openEditForm(memory)}
                          className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors"
                          aria-label="编辑记忆"
                          title="编辑"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => setConfirmDeleteId(memory.id)}
                          className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"
                          aria-label="删除记忆"
                          title="删除"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* 底部 */}
        <div className="flex items-center justify-between px-5 py-3 border-t border-border shrink-0">
          <span className="text-[10px] text-muted-foreground/60">
            只有创建者或管理员可以编辑 / 删除
          </span>
          <Button variant="ghost" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </div>
  );

  return (
    <>
      {createPortal(dialog, document.body)}
      <ConfirmDialog
        open={confirmDeleteId !== null}
        onClose={() => {
          if (!deleting) setConfirmDeleteId(null);
        }}
        onConfirm={() => void handleConfirmDelete()}
        variant="danger"
        title="删除记忆"
        message="确定删除这条长期记忆吗？删除后 AI 将不再记得这件事。"
        loading={deleting}
      />
    </>
  );
}
