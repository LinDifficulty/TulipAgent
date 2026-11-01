/**
 * 安卓硬件返回键适配。
 *
 * 原生 MainActivity 会调用 window.__tulipHandleBack()：
 * - 返回 true：Web 已处理（关闭弹窗 / 返回上一级页面）；
 * - 返回 false：由原生继续处理（WebView 历史后退，或退到后台）。
 *
 * 弹窗在本项目里统一采用「fixed inset-0 + absolute inset-0 遮罩」结构，
 * 因此这里直接点击最上层弹窗的遮罩，等价于用户点空白处关闭，
 * 不需要给每个弹窗单独注册回调；页面级导航通过 useBackHandler 注册。
 */
import { useEffect, useRef } from "react";

const OVERLAY_CLASS_SELECTOR = '[class*="inset-0"]';

type BackHandler = () => boolean;

const backHandlers: BackHandler[] = [];

export function registerBackHandler(handler: BackHandler): () => void {
  backHandlers.push(handler);
  return () => {
    const index = backHandlers.lastIndexOf(handler);
    if (index >= 0) backHandlers.splice(index, 1);
  };
}

function isFullScreenFixed(element: HTMLElement): boolean {
  const style = window.getComputedStyle(element);
  if (style.position !== "fixed") return false;
  if (style.display === "none" || style.visibility === "hidden") return false;
  if (Number(style.opacity) === 0) return false;

  const rect = element.getBoundingClientRect();
  return (
    rect.width >= window.innerWidth * 0.9 &&
    rect.height >= window.innerHeight * 0.9
  );
}

/** 弹窗的关闭遮罩是根节点下第一个 absolute inset-0 子元素 */
function findBackdrop(element: HTMLElement): HTMLElement | null {
  for (const child of Array.from(element.children)) {
    if (!(child instanceof HTMLElement)) continue;
    const className = child.className;
    if (
      typeof className === "string" &&
      className.includes("absolute") &&
      className.includes("inset-0")
    ) {
      return child;
    }
  }
  return null;
}

/** 关闭最上层弹窗 / 浮层；返回是否有可关闭的层 */
function closeTopOverlay(): boolean {
  if (typeof document === "undefined") return false;

  const overlays: HTMLElement[] = [];
  document
    .querySelectorAll<HTMLElement>(OVERLAY_CLASS_SELECTOR)
    .forEach((element) => {
      if (isFullScreenFixed(element)) overlays.push(element);
    });

  // 取 DOM 顺序最后一个：后挂载的弹窗在最上面（嵌套弹窗同理）
  const top = overlays[overlays.length - 1];
  if (!top) return false;

  (findBackdrop(top) ?? top).click();
  return true;
}

/** 处理一次返回操作，true 表示已被 Web 消费 */
export function handleAppBack(): boolean {
  if (closeTopOverlay()) return true;

  for (let index = backHandlers.length - 1; index >= 0; index -= 1) {
    try {
      if (backHandlers[index]()) return true;
    } catch {
      // 单个处理器异常不应阻塞其他处理器
    }
  }
  return false;
}

/** 在根布局安装给原生调用的入口，返回卸载函数 */
export function installBackBridge(): () => void {
  if (typeof window === "undefined") return () => {};
  window.__tulipHandleBack = handleAppBack;
  return () => {
    if (window.__tulipHandleBack === handleAppBack) {
      delete window.__tulipHandleBack;
    }
  };
}

/**
 * 注册页面级返回处理器。后注册的优先执行；
 * 处理器返回 true 表示已消费本次返回。
 */
export function useBackHandler(handler: BackHandler, enabled = true): void {
  const handlerRef = useRef(handler);

  useEffect(() => {
    handlerRef.current = handler;
  }, [handler]);

  useEffect(() => {
    if (!enabled) return;
    return registerBackHandler(() => handlerRef.current());
  }, [enabled]);
}

declare global {
  interface Window {
    __tulipHandleBack?: () => boolean;
  }
}
