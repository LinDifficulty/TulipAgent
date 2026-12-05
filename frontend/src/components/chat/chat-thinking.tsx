"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronRight, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";

export type ThinkingPhase = "thinking" | "answering" | "done";

interface ChatThinkingProps {
  /** 推理过程正文（模型思考 + agent 节点/工具操作） */
  text: string;
  phase: ThinkingPhase;
  /** 从开始思考到开始输出答案的耗时（毫秒） */
  thinkingMs?: number;
}

/** 思考耗时的中文展示：1 秒内不显示小数，10 秒内保留一位，再长取整 */
function formatDuration(ms: number): string {
  const seconds = ms / 1000;
  if (seconds < 1) return "不到 1 秒";
  if (seconds < 10) return `${seconds.toFixed(1)} 秒`;
  return `${Math.round(seconds)} 秒`;
}

/**
 * DeepSeek 风格的思考过程面板：
 * - 默认收起：思考中显示「正在思考 X 秒」并实时计时，
 *   答案开始后显示「已深度思考（用时 X 秒）」；
 * - 点击可展开查看完整过程，展开后仍会跟随最新内容自动滚动；
 * - 用户手动展开/收起后，不再自动改变状态。
 */
export function ChatThinking({ text, phase, thinkingMs }: ChatThinkingProps) {
  // null = 默认收起；true/false = 用户手动指定
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  // 思考中的实时计时（服务端 thinkingMs 要等答案开始才返回）
  const [elapsedMs, setElapsedMs] = useState(0);
  const bodyRef = useRef<HTMLDivElement>(null);

  const isThinking = phase === "thinking";
  const collapsed = manualOpen !== true;
  const hasText = text.trim().length > 0;

  // 每次进入思考阶段（含工具调用后重新计时）都从 0 开始计时
  useEffect(() => {
    if (!isThinking) {
      setElapsedMs(0);
      return;
    }
    const startedAt = Date.now();
    setElapsedMs(0);
    const timer = window.setInterval(() => {
      setElapsedMs(Date.now() - startedAt);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isThinking]);

  // 思考过程始终展示最新内容：面板展开时把内部滚动条保持在最下方
  useEffect(() => {
    if (collapsed) return;
    const body = bodyRef.current;
    if (!body) return;
    body.scrollTop = body.scrollHeight;
  }, [text, collapsed, phase]);

  const label = isThinking
    ? `正在思考 ${Math.max(1, Math.floor(elapsedMs / 1000))} 秒`
    : thinkingMs !== undefined
      ? `已深度思考（用时 ${formatDuration(thinkingMs)}）`
      : "已深度思考";

  return (
    <div className="w-full min-w-0">
      <button
        type="button"
        onClick={() => setManualOpen(collapsed)}
        aria-expanded={!collapsed}
        className={cn(
          "flex items-center gap-1.5 rounded-lg py-1 text-xs font-medium transition-colors",
          "text-muted-foreground hover:text-foreground",
          collapsed ? "px-1 -ml-1" : "px-0"
        )}
      >
        <ChevronRight
          className={cn(
            "h-3.5 w-3.5 shrink-0 transition-transform duration-200",
            !collapsed && "rotate-90"
          )}
        />
        <Sparkles
          className={cn(
            "h-3.5 w-3.5 shrink-0",
            isThinking ? "animate-pulse text-primary/80" : "text-muted-foreground/80"
          )}
        />
        <span>{label}</span>
      </button>

      {!collapsed && (
        <div className="mt-1.5 rounded-xl border border-border/60 bg-muted/40 px-3.5 py-3 text-[13px] leading-[1.75] text-muted-foreground shadow-sm animate-fade-in">
          <div
            ref={bodyRef}
            className="max-h-[320px] overflow-y-auto scroll-container whitespace-pre-wrap break-words"
          >
            {hasText ? text : "正在思考…"}
            {isThinking && (
              <span className="ml-0.5 inline-block h-3.5 w-[6px] translate-y-[2px] rounded-[1px] bg-muted-foreground/50 animate-pulse" />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
