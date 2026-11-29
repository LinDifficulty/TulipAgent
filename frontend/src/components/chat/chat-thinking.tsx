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

function PulsingDots() {
  return (
    <span className="inline-flex items-center gap-1 ml-1 align-middle">
      {[0, 1, 2].map((index) => (
        <span
          key={index}
          className="inline-block h-1 w-1 rounded-full bg-muted-foreground/60"
          style={{
            animation: `typing-pulse 1.4s ease-in-out ${index * 0.2}s infinite`,
          }}
        />
      ))}
    </span>
  );
}

/**
 * DeepSeek 风格的思考过程面板：
 * - 思考中默认展开，灰色显示模型推理与 agent 的工具调用/结果；
 * - 答案开始输出后自动收起，只保留一行「已深度思考（用时 X 秒）」，
 *   点击可以重新展开查看完整思考过程；
 * - 用户手动展开/收起后，不再自动改变状态。
 */
export function ChatThinking({ text, phase, thinkingMs }: ChatThinkingProps) {
  // null = 跟随阶段自动展开/收起；true/false = 用户手动指定
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  const isThinking = phase === "thinking";
  const collapsed = manualOpen === null ? !isThinking : !manualOpen;
  const hasText = text.trim().length > 0;

  // 思考过程始终展示最新内容：面板展开时把内部滚动条保持在最下方
  useEffect(() => {
    if (collapsed) return;
    const body = bodyRef.current;
    if (!body) return;
    body.scrollTop = body.scrollHeight;
  }, [text, collapsed, phase]);

  const label = isThinking
    ? "正在思考"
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
        {isThinking && !hasText && <PulsingDots />}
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
