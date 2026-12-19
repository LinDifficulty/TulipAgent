"use client";

import { cn } from "@/lib/utils";
import { chatFileUrl, type ChatAttachmentInfo } from "@/lib/api";
import { ChatAttachments } from "./chat-attachments";
import { ChatThinking, type ThinkingPhase } from "./chat-thinking";
import { User, Bot, Volume2, Square, Loader2 } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import type { Components } from "react-markdown";

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: Date;
  /** 用户消息附带的图片/文件（助手消息不使用） */
  attachments?: ChatAttachmentInfo[];
  /** 推理过程（模型思考 + agent 工具操作），灰色思考面板使用 */
  thinking?: string;
  /** 思考耗时（毫秒），从开始思考到开始输出答案 */
  thinkingMs?: number;
  /** 助手消息的流式阶段；历史消息为 done */
  phase?: ThinkingPhase;
}

interface ChatMessageProps {
  message: Message;
  /** 图片加载完成后通知列表（用于保持滚动贴底） */
  onMediaLoad?: () => void;
  /** 是否显示语音播报按钮（DeepSeek TTS 可用时） */
  canSpeak?: boolean;
  /** 当前消息的语音播报状态 */
  speechState?: "idle" | "loading" | "playing";
  /** 点击播报 / 停止播报 */
  onToggleSpeech?: () => void;
}

const markdownComponents: Components = {
  // 代码块
  pre: ({ children }) => (
    <pre className="bg-muted/60 rounded-lg p-3 my-2 overflow-x-auto text-[13px] leading-relaxed">
      {children}
    </pre>
  ),
  code: ({ className, children, ...props }) => {
    const isInline = !className?.includes("hljs");
    if (isInline) {
      return (
        <code
          className="bg-muted/60 rounded px-1.5 py-0.5 text-[13px] font-mono"
          {...props}
        >
          {children}
        </code>
      );
    }
    return (
      <code className={cn("font-mono text-[13px]", className)} {...props}>
        {children}
      </code>
    );
  },
  // 段落
  p: ({ children }) => <p className="mb-1.5 last:mb-0">{children}</p>,
  // 链接
  a: ({ href, children }) => {
    const rawHref = href ?? "";
    const isFile = rawHref.startsWith("/files/");
    const resolved = isFile ? chatFileUrl(rawHref) : rawHref;
    // 生成的文件提供下载；跨域时 download 属性会被浏览器忽略，但链接仍然可用
    const isGenerated = rawHref.startsWith("/files/chat/generated/");
    return (
      <a
        href={resolved}
        target="_blank"
        rel="noopener noreferrer"
        {...(isGenerated ? { download: "" } : {})}
        className="text-primary underline underline-offset-2 hover:opacity-80"
      >
        {children}
      </a>
    );
  },
  // 图片（图片处理工具生成的九宫格拆分图等）—— 点击可打开原图
  img: ({ src, alt }) => {
    const rawSrc = typeof src === "string" ? src : "";
    const resolved = rawSrc.startsWith("/files/") ? chatFileUrl(rawSrc) : rawSrc;
    return (
      <a
        href={resolved}
        target="_blank"
        rel="noopener noreferrer"
        className="my-1.5 inline-block"
      >
        <img
          src={resolved}
          alt={alt ?? ""}
          loading="lazy"
          className="max-h-64 w-auto max-w-full rounded-lg border border-border object-contain"
        />
      </a>
    );
  },
  // 列表
  ul: ({ children }) => (
    <ul className="list-disc pl-5 my-1.5 space-y-0.5">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="list-decimal pl-5 my-1.5 space-y-0.5">{children}</ol>
  ),
  li: ({ children }) => <li className="pl-0.5">{children}</li>,
  // 标题
  h1: ({ children }) => (
    <h1 className="text-lg font-bold mt-3 mb-1.5">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="text-base font-semibold mt-2.5 mb-1">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="text-sm font-semibold mt-2 mb-1">{children}</h3>
  ),
  // 引用
  blockquote: ({ children }) => (
    <blockquote className="border-l-[3px] border-primary/30 pl-3 my-2 italic text-muted-foreground">
      {children}
    </blockquote>
  ),
  // 分割线
  hr: () => <hr className="my-3 border-border/60" />,
  // 表格
  table: ({ children }) => (
    <div className="overflow-x-auto my-2">
      <table className="min-w-full border-collapse text-[13px]">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-muted/40">{children}</thead>,
  th: ({ children }) => (
    <th className="border border-border px-3 py-1.5 text-left font-semibold">
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td className="border border-border px-3 py-1.5">{children}</td>
  ),
  // 加粗
  strong: ({ children }) => (
    <strong className="font-semibold">{children}</strong>
  ),
  // 删除线
  del: ({ children }) => (
    <del className="line-through text-muted-foreground">{children}</del>
  ),
};

export function ChatMessage({
  message,
  onMediaLoad,
  canSpeak = false,
  speechState = "idle",
  onToggleSpeech,
}: ChatMessageProps) {
  const isUser = message.role === "user";
  const showThinking =
    !isUser &&
    (!!message.thinking?.trim() || message.phase === "thinking");
  // 思考阶段还没有答案时，不显示空的回复气泡
  const showBubble = isUser || !!message.content || message.phase !== "thinking";
  const finished = message.phase !== "thinking" && message.phase !== "answering";
  const showSpeakButton =
    !isUser && canSpeak && finished && !!message.content.trim() && !!onToggleSpeech;

  return (
    <div
      className={cn(
        "flex gap-3 md:gap-3.5 py-2.5 md:py-3.5",
        isUser ? "flex-row-reverse" : "flex-row"
      )}
    >
      {/* 头像 */}
      <div className="relative shrink-0">
        <div
          className={cn(
            "flex h-9 w-9 md:h-10 md:w-10 select-none items-center justify-center rounded-full relative z-10 transition-transform duration-200 hover:scale-105",
            isUser
              ? "bg-primary text-primary-foreground shadow-sm shadow-primary/20"
              : "bg-secondary text-secondary-foreground"
          )}
        >
          {isUser ? (
            <User className="h-4 w-4 md:h-[18px] md:w-[18px]" />
          ) : (
            <Bot className="h-4 w-4 md:h-[18px] md:w-[18px]" />
          )}
        </div>
      </div>

      {/* 消息内容 */}
      <div
        className={cn(
          "flex flex-col gap-1.5 min-w-0 max-w-[83%] md:max-w-[72%]",
          isUser ? "items-end" : "items-start"
        )}
      >
        {showThinking && (
          <ChatThinking
            text={message.thinking ?? ""}
            phase={message.phase ?? "done"}
            thinkingMs={message.thinkingMs}
          />
        )}

        {showBubble && (
          <div
            className={cn(
              "relative px-4 py-3 md:px-5 md:py-3.5 text-[14px] leading-[1.7]",
              isUser
                ? [
                    "bg-primary text-primary-foreground",
                    "rounded-2xl rounded-tr-md",
                    "shadow-sm shadow-primary/15",
                  ]
                : [
                    "bg-card",
                    "border border-border/80",
                    "text-card-foreground",
                    "rounded-2xl rounded-tl-md",
                    "shadow-sm",
                  ]
            )}
          >
            {isUser ? (
              <div className="text-render-optimized">
                {message.content && (
                  <p className="whitespace-pre-wrap break-words">
                    {message.content}
                  </p>
                )}
                {message.attachments && message.attachments.length > 0 && (
                  <div className={message.content ? "mt-1.5" : ""}>
                    <ChatAttachments
                      attachments={message.attachments}
                      onImageLoad={onMediaLoad}
                    />
                  </div>
                )}
              </div>
            ) : (
              <div className="markdown-body">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  rehypePlugins={[rehypeHighlight]}
                  components={markdownComponents}
                >
                  {message.content}
                </ReactMarkdown>
                {message.phase === "answering" && (
                  <span className="ml-0.5 inline-block h-[14px] w-[6px] translate-y-[2px] rounded-[1px] bg-primary/60 animate-pulse" />
                )}
              </div>
            )}
          </div>
        )}

        <div
          className={cn(
            "flex items-center gap-1",
            isUser ? "flex-row-reverse pr-2" : "flex-row pl-2"
          )}
        >
          <span className="text-[10px] md:text-[11px] text-muted-foreground/60 px-1 font-normal tabular-nums">
            {message.timestamp.toLocaleTimeString("zh-CN", {
              hour: "2-digit",
              minute: "2-digit",
            })}
          </span>
          {showSpeakButton && (
            <button
              type="button"
              onClick={onToggleSpeech}
              disabled={speechState === "loading"}
              title={
                speechState === "playing"
                  ? "停止播报"
                  : speechState === "loading"
                    ? "正在合成语音…"
                    : "语音播报这条回复"
              }
              aria-label={
                speechState === "playing" ? "停止播报" : "语音播报这条回复"
              }
              className={cn(
                "inline-flex items-center gap-1 h-6 px-2 rounded-full text-[10px] md:text-[11px] font-medium transition-colors disabled:cursor-default",
                speechState === "playing"
                  ? "text-primary bg-primary/10"
                  : "text-muted-foreground/70 hover:text-primary hover:bg-primary/10"
              )}
              style={{ touchAction: "manipulation" }}
            >
              {speechState === "loading" ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : speechState === "playing" ? (
                <Square className="h-3 w-3 fill-current" />
              ) : (
                <Volume2 className="h-3.5 w-3.5" />
              )}
              <span>
                {speechState === "playing"
                  ? "停止"
                  : speechState === "loading"
                    ? "合成中"
                    : "播报"}
              </span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
