export type ToastTone = "success" | "error" | "info";

export interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
}

type Listener = (toasts: ToastItem[]) => void;

let current: ToastItem[] = [];
let listeners: Listener[] = [];
let seq = 0;

function emit(): void {
  for (const listener of listeners) listener(current);
}

export function getToasts(): ToastItem[] {
  return current;
}

export function subscribeToasts(listener: Listener): () => void {
  listeners = [...listeners, listener];
  return () => {
    listeners = listeners.filter((item) => item !== listener);
  };
}

export function dismissToast(id: number): void {
  current = current.filter((toast) => toast.id !== id);
  emit();
}

/** 页面顶部轻提示，自动消失，无需手动关闭 */
export function showToast(
  message: string,
  tone: ToastTone = "success",
  duration = 2800
): void {
  if (!message) return;
  const id = ++seq;
  // 最多同时展示 3 条，避免刷屏
  current = [...current, { id, message, tone }].slice(-3);
  emit();
  if (typeof window !== "undefined") {
    window.setTimeout(() => dismissToast(id), duration);
  }
}
