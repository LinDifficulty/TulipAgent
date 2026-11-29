"use client";

import {
  useState,
  useRef,
  type KeyboardEvent,
  type ClipboardEvent,
  type ChangeEvent,
} from "react";
import { Paperclip, Send } from "lucide-react";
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
}

export function ChatInput({
  onSend,
  disabled,
  attachments,
  onAddFiles,
  onRemoveAttachment,
  uploading = false,
}: ChatInputProps) {
  const [message, setMessage] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const sendingRef = useRef(false);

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
      <div className="border-t border-border bg-background/80 backdrop-blur-sm">
        {attachments.length > 0 && (
          <div className="px-3 pt-3 md:px-4 md:pt-4">
            <PendingAttachments
              attachments={attachments}
              onRemove={onRemoveAttachment}
            />
          </div>
        )}
        <div className="flex gap-2 p-3 md:p-4">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={() => fileInputRef.current?.click()}
            disabled={disabled}
            aria-label="添加附件"
            title="添加附件"
            style={{ touchAction: "manipulation" }}
            className="h-11 w-11 md:h-11 md:w-11 shrink-0 rounded-xl text-muted-foreground hover:text-primary"
          >
            <Paperclip className="h-5 w-5" />
          </Button>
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
