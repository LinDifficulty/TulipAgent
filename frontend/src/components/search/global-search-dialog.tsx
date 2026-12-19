"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Loader2, Search, X } from "lucide-react";
import {
  globalSearch,
  type NotificationLink,
  type SearchResultGroup,
  type SearchResultItem,
} from "@/lib/api";

interface GlobalSearchDialogProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (link: NotificationLink | null | undefined) => void;
}

const DEBOUNCE_MS = 280;
const RESULT_LIMIT = 6;

/** 打开全局搜索时派发的窗口事件（可选快捷键入口） */
export const OPEN_GLOBAL_SEARCH_EVENT = "tulip:open-global-search";

const DOMAIN_ICONS: Record<string, string> = {
  events: "📅",
  todos: "✅",
  anniversaries: "🎉",
  worklogs: "📝",
  tasks: "📋",
  shopping: "🛒",
  rentals: "🏠",
  dishes: "🍳",
  menu_orders: "🍽️",
  wishes: "🌠",
  memories: "🧠",
  conversations: "💬",
};

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function Highlighted({ text, query }: { text: string; query: string }) {
  const trimmed = query.trim();
  if (!trimmed) return <>{text}</>;
  const regex = new RegExp(`(${escapeRegExp(trimmed)})`, "gi");
  const parts = text.split(regex);
  return (
    <>
      {parts.map((part, index) =>
        part.toLowerCase() === trimmed.toLowerCase() ? (
          <mark
            key={index}
            className="bg-amber-200/80 dark:bg-amber-500/30 text-inherit rounded-[3px] px-0.5"
          >
            {part}
          </mark>
        ) : (
          <span key={index}>{part}</span>
        )
      )}
    </>
  );
}

export function GlobalSearchDialog({
  open,
  onClose,
  onNavigate,
}: GlobalSearchDialogProps) {
  const [query, setQuery] = useState("");
  const [groups, setGroups] = useState<SearchResultGroup[]>([]);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // 每次打开重置并聚焦
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (open) {
      setQuery("");
      setGroups([]);
      setSearching(false);
      setSearched(false);
      setError("");
      window.setTimeout(() => inputRef.current?.focus(), 30);
    } else {
      abortRef.current?.abort();
      abortRef.current = null;
    }
  }, [open]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const runSearch = useCallback(async (q: string) => {
    abortRef.current?.abort();
    const trimmed = q.trim();
    if (!trimmed) {
      setGroups([]);
      setSearching(false);
      setSearched(false);
      setError("");
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setSearching(true);
    setError("");
    try {
      const data = await globalSearch(trimmed, RESULT_LIMIT, controller.signal);
      if (controller.signal.aborted) return;
      setGroups(data.groups || []);
      setSearched(true);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(err instanceof Error && err.message ? err.message : "搜索失败");
      setGroups([]);
      setSearched(true);
    } finally {
      if (!controller.signal.aborted) setSearching(false);
    }
  }, []);

  // 防抖搜索
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setGroups([]);
      setSearched(false);
      setSearching(false);
      setError("");
      return;
    }
    const timer = window.setTimeout(() => {
      void runSearch(trimmed);
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [query, open, runSearch]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open || typeof document === "undefined") return null;

  const handleSelect = (item: SearchResultItem) => {
    onClose();
    onNavigate(item.link ?? null);
  };

  const totalResults = groups.reduce((sum, group) => sum + group.items.length, 0);
  const hasQuery = query.trim().length > 0;

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[8vh] md:pt-[12vh]">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={onClose}
      />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-xl w-[94vw] max-w-xl mx-4 max-h-[78vh] flex flex-col overflow-hidden animate-fade-in-up">
        {/* 搜索框 */}
        <div className="flex items-center gap-2 px-4 py-3 border-b border-border shrink-0">
          <Search className="h-4 w-4 text-muted-foreground shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                onClose();
              }
            }}
            placeholder="搜索日程、待办、纪念日、愿望、记忆、聊天记录…"
            className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none"
          />
          {searching && (
            <Loader2 className="h-4 w-4 text-muted-foreground animate-spin shrink-0" />
          )}
          <button
            onClick={onClose}
            className="h-7 w-7 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors shrink-0"
            aria-label="关闭搜索"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 结果区 */}
        <div className="flex-1 overflow-y-auto p-3">
          {!hasQuery ? (
            <div className="text-center py-10 px-4">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <Search className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-sm text-muted-foreground">
                输入关键词，全局搜索你们的记录
              </p>
              <p className="text-xs text-muted-foreground/60 mt-1.5 leading-relaxed">
                支持日程、待办、纪念日、工作日志、工作任务、购物清单、
                水电读数、菜品、菜单、愿望清单、长期记忆和聊天记录
              </p>
            </div>
          ) : error ? (
            <div className="text-center py-10">
              <p className="text-sm text-destructive">{error}</p>
            </div>
          ) : searched && !searching && totalResults === 0 ? (
            <div className="text-center py-10">
              <p className="text-sm text-muted-foreground">
                没有找到与「{query.trim()}」相关的内容
              </p>
            </div>
          ) : groups.length === 0 && searching ? (
            <div className="space-y-2 p-1">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-12 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : (
            <div className="space-y-4">
              {groups.map((group) => (
                <div key={group.domain}>
                  <div className="flex items-center gap-1.5 px-1 mb-1.5">
                    <span className="text-xs">
                      {DOMAIN_ICONS[group.domain] || "🔎"}
                    </span>
                    <span className="text-[11px] font-semibold text-muted-foreground">
                      {group.label}
                    </span>
                    <span className="text-[10px] text-muted-foreground/50">
                      {group.items.length}
                      {group.has_more ? "+" : ""}
                    </span>
                  </div>
                  <div className="space-y-1">
                    {group.items.map((item) => (
                      <button
                        key={`${group.domain}-${item.id}`}
                        onClick={() => handleSelect(item)}
                        className="w-full text-left px-3 py-2.5 rounded-lg border border-transparent hover:border-border hover:bg-muted/50 transition-all"
                      >
                        <p className="text-sm font-medium text-foreground truncate">
                          <Highlighted text={item.title} query={query} />
                        </p>
                        {item.subtitle && (
                          <p className="text-[11px] text-muted-foreground mt-0.5 truncate">
                            <Highlighted text={item.subtitle} query={query} />
                          </p>
                        )}
                        {item.snippet && (
                          <p className="text-xs text-muted-foreground/80 mt-0.5 line-clamp-2 break-words">
                            <Highlighted text={item.snippet} query={query} />
                          </p>
                        )}
                      </button>
                    ))}
                    {group.has_more && (
                      <p className="px-3 text-[10px] text-muted-foreground/50">
                        仅显示前 {group.items.length} 条，输入更精确的关键词可以看到更多
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
