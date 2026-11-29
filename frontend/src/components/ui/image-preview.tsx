"use client";

/* eslint-disable @next/next/no-img-element */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

interface ImagePreviewProps {
  /** 原图地址 */
  src: string;
  /** 图片说明，用于无障碍标签和预览底部文字 */
  alt: string;
  /** 缩略图内容 */
  children: ReactNode;
  /** 触发按钮的样式（尺寸、圆角、溢出裁切等由调用方决定） */
  className?: string;
  /** 覆盖默认的无障碍标签 */
  label?: string;
}

/**
 * 图片点按预览：点击缩略图后全屏查看原图。
 *
 * 浮层沿用项目里弹窗的统一结构（fixed inset-0 + 首个子元素 absolute inset-0 遮罩），
 * 安卓硬件返回键会自动关闭它（见 lib/back-navigation.ts）。
 */
export function ImagePreview({
  src,
  alt,
  children,
  className,
  label,
}: ImagePreviewProps) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);

  const handleClose = useCallback(() => {
    setOpen(false);
    // 关闭后把焦点还给触发预览的缩略图，键盘用户不会丢失位置
    triggerRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    // 门户渲染完成后把焦点移入弹窗
    closeButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        handleClose();
      } else if (event.key === "Tab") {
        // 弹窗内只有关闭按钮可聚焦，Tab 保持在弹窗内
        event.preventDefault();
        closeButtonRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, handleClose]);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={(event) => {
          // 缩略图可能位于可点击的卡片/按钮内，预览不应顺带触发外层操作
          event.stopPropagation();
          setOpen(true);
        }}
        className={className}
        aria-label={label ?? `查看${alt}大图`}
      >
        {children}
      </button>

      {open &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`${alt}预览`}
            className="fixed inset-0 z-[60] flex items-center justify-center"
            onClick={handleClose}
          >
            <div className="absolute inset-0 bg-black/85 animate-fade-in" />

            <div
              className="relative z-10 flex max-h-full max-w-full flex-col items-center gap-3 p-6 animate-scale-in"
              onClick={(event) => event.stopPropagation()}
            >
              <img
                src={src}
                alt={alt}
                className="max-h-[78vh] max-w-[92vw] rounded-xl object-contain shadow-2xl"
              />
              <p className="max-w-[92vw] truncate text-center text-sm text-white/80">
                {alt}
              </p>
            </div>

            <button
              ref={closeButtonRef}
              type="button"
              onClick={(event) => {
                event.stopPropagation();
                handleClose();
              }}
              className="absolute right-4 top-[calc(env(safe-area-inset-top)+1rem)] z-20 flex h-10 w-10 items-center justify-center rounded-full bg-white/10 text-white/80 backdrop-blur-sm transition-colors hover:bg-white/20 hover:text-white"
              aria-label="关闭预览"
            >
              <X className="h-5 w-5" />
            </button>
          </div>,
          document.body
        )}
    </>
  );
}
