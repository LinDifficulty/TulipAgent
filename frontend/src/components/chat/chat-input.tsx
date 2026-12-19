"use client";

import {
  useState,
  useEffect,
  useRef,
  type KeyboardEvent,
  type ClipboardEvent,
  type ChangeEvent,
} from "react";
import {
  Paperclip,
  Send,
  Image as ImageIcon,
  FileText,
  PhoneCall,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PendingAttachments } from "./chat-attachments";
import type { PendingAttachment } from "@/lib/chat-files";
import { showToast } from "@/lib/toast";

interface ChatInputProps {
  /** 发送消息；返回 true 表示发送成功，输入框才会清空 */
  onSend: (message: string) => Promise<boolean>;
  disabled?: boolean;
  /** 待发送的附件（上传中 / 已上传） */
  attachments: PendingAttachment[];
  /** 选择、粘贴或拖入新文件 */
  onAddFiles: (files: File[]) => void;
  /** 移除某个待发送附件 */
  onRemoveAttachment: (localId: string) => void;
  /** 是否还有附件在上传 */
  uploading?: boolean;
  /** 是否显示电话模式入口（DeepSeek 语音可用时显示） */
  callEnabled?: boolean;
  /** 点击电话模式按钮（由聊天容器打开全屏通话界面） */
  onStartCall?: () => void;
}

export function ChatInput({
  onSend,
  disabled,
  attachments,
  onAddFiles,
  onRemoveAttachment,
  uploading = false,
  callEnabled = false,
  onStartCall,
}: ChatInputProps) {
  const [message, setMessage] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const photoInputRef = useRef<HTMLInputElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const sendingRef = useRef(false);

  // 点击菜单外部或按 Esc 关闭「照片 / 文件」菜单
  useEffect(() => {
    if (!menuOpen) return;
    const handlePointerDown = (e: PointerEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleEscape = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [menuOpen]);

  const readyCount = attachments.filter(
    (item) => item.status === "ready"
  ).length;
  const trimmed = message.trim();

  const handleSend = async () => {
    if (disabled || sendingRef.current) return;
    if (uploading) {
      showToast("附件还在上传中，请稍候", "info");
      return;
    }
    if (!trimmed && readyCount === 0) return;

    sendingRef.current = true;
    try {
      const sent = await onSend(trimmed);
      // 发送成功才清空；失败时保留文字与附件，方便用户直接重试
      if (sent) setMessage("");
    } finally {
      sendingRef.current = false;
      inputRef.current?.focus();
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void handleSend();
    }
  };

  const handlePaste = (e: ClipboardEvent<HTMLInputElement>) => {
    const files = e.clipboardData?.files;
    if (files && files.length > 0) {
      e.preventDefault();
      onAddFiles(Array.from(files));
    }
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files.length > 0) {
      onAddFiles(Array.from(files));
    }
    // 清空 value，保证再次选择同一个文件也能触发 onChange
    e.target.value = "";
  };

  // 上传中仍允许点击发送按钮（点击后提示“附件还在上传中”），
  // 只有等待回复或没有可发送内容时才禁用。
  const canSend =
    !disabled && (trimmed.length > 0 || readyCount > 0);

  return (
    <div className="relative z-10 shrink-0">
      {/* 移动端菜单打开时压暗聊天区并拦截点击：让浮动菜单和背后的消息内容区分开，
          点任意空白处即可关闭（桌面端保持原样） */}
      {menuOpen && (
        <div
          aria-hidden="true"
          className="fixed inset-0 z-0 bg-black/20 md:hidden"
          onClick={() => setMenuOpen(false)}
        />
      )}
      <div className="relative z-10 border-t border-border bg-background/80 backdrop-blur-sm">
        {attachments.length > 0 && (
          <div className="px-3 pt-3 md:px-4 md:pt-4">
            <PendingAttachments
              attachments={attachments}
              onRemove={onRemoveAttachment}
            />
          </div>
        )}
        <div className="flex gap-2 p-3 md:p-4">
          <div ref={menuRef} className="relative shrink-0">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => setMenuOpen((open) => !open)}
              disabled={disabled}
              aria-label="添加附件"
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              title="添加附件"
              style={{ touchAction: "manipulation" }}
              className="h-11 w-11 md:h-11 md:w-11 rounded-xl text-muted-foreground hover:text-primary"
            >
              <Paperclip className="h-5 w-5" />
            </Button>
            {menuOpen && (
              <div
                role="menu"
                className="absolute bottom-full left-0 z-20 mb-2 w-32 overflow-hidden rounded-xl border border-border bg-card text-card-foreground shadow-xl"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    photoInputRef.current?.click();
                  }}
                  className="flex w-full items-center gap-2 px-3 py-2.5 text-sm text-foreground hover:bg-muted active:bg-muted"
                  style={{ touchAction: "manipulation" }}
                >
                  <ImageIcon className="h-4 w-4 text-primary" />
                  照片
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    fileInputRef.current?.click();
                  }}
                  className="flex w-full items-center gap-2 border-t border-border px-3 py-2.5 text-sm text-foreground hover:bg-muted active:bg-muted"
                  style={{ touchAction: "manipulation" }}
                >
                  <FileText className="h-4 w-4 text-primary" />
                  文件
                </button>
              </div>
            )}
          </div>
          {/* 照片：accept="image/*" 让手机端直接打开相册 / 图库选择器 */}
          <input
            ref={photoInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={handleFileChange}
          />
          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={handleFileChange}
          />

          <Input
            ref={inputRef}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            placeholder="输入消息..."
            disabled={disabled}
            className="flex-1 h-11 md:h-11 text-sm bg-muted/50 border-border focus-visible:bg-background rounded-xl"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="sentences"
          />
          {callEnabled && (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={onStartCall}
              disabled={disabled}
              title="电话模式：和 AI 语音通话"
              aria-label="电话模式"
              style={{ touchAction: "manipulation" }}
              className="h-11 w-11 md:h-11 md:w-11 shrink-0 rounded-xl text-muted-foreground hover:text-primary"
            >
              <PhoneCall className="h-5 w-5" />
            </Button>
          )}
          <Button
            onClick={() => void handleSend()}
            disabled={!canSend}
            size="icon"
            title={uploading ? "附件上传中…" : "发送"}
            style={{ touchAction: "manipulation" }}
            className={`h-11 w-11 md:h-11 md:w-11 shrink-0 rounded-xl transition-all duration-200 ${
              canSend
                ? "shadow-md hover:shadow-lg hover:shadow-primary/20"
                : ""
            }`}
          >
            <Send
              className={`h-4 w-4 transition-transform duration-200 ${
                canSend ? "scale-100" : "scale-90 opacity-50"
              }`}
            />
          </Button>
        </div>
        {/* Safe area padding for iPhone */}
        <div className="h-[env(safe-area-inset-bottom,0px)] md:hidden" />
      </div>
    </div>
  );
}
