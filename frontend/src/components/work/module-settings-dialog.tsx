"use client";

import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { createPortal } from "react-dom";
import { GripVertical, LayoutGrid, RotateCcw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  MODULE_BY_KEY,
  getDefaultModulePreferences,
  type ModulePreference,
  type WorkModuleKey,
} from "./work-modules";

interface ModuleSettingsDialogProps {
  open: boolean;
  /** 当前账号已保存的模块偏好 */
  preferences: ModulePreference[];
  onClose: () => void;
  /** 保存到服务端；返回是否成功（失败时保留草稿供重试） */
  onSave: (preferences: ModulePreference[]) => Promise<boolean>;
}

/** 列表行间距（space-y-2） */
const ROW_GAP = 8;
/** 拖动到列表上下边缘多少像素内开始自动滚动 */
const DRAG_EDGE = 48;
/** 拖入列表边缘时每次滚动距离 */
const DRAG_SCROLL_STEP = 10;

interface DragRect {
  key: WorkModuleKey;
  /** 相对列表滚动内容顶部的坐标（不受滚动影响） */
  top: number;
  height: number;
}

interface DragState {
  key: WorkModuleKey;
  index: number;
  startY: number;
  startScrollTop: number;
  /** 真实内容的最大 scrollTop（不受拖动位移撑大的溢出影响） */
  maxScrollTop: number;
  /** 相对拖动起点的位移（含自动滚动补偿） */
  travel: number;
  targetIndex: number;
  pointerId: number;
  /** 一行（含行间距）的高度 */
  step: number;
  rects: DragRect[];
  /** 可见模块区的起止下标，拖动不跨越显示/隐藏区 */
  sectionStart: number;
  sectionEnd: number;
}

/** 隐藏的模块稳定地排到末尾，显示中的模块保持原有相对顺序 */
function sortByVisibility(items: ModulePreference[]): ModulePreference[] {
  return [...items].sort((a, b) => Number(b.visible) - Number(a.visible));
}

function moveItem(
  items: ModulePreference[],
  from: number,
  to: number
): ModulePreference[] {
  if (from === to) return items;
  const next = [...items];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

/** 拖动过程中每一行的位移样式 */
function getDragStyle(
  drag: DragState | null,
  index: number
): CSSProperties | undefined {
  if (!drag) return undefined;
  if (index === drag.index) {
    return {
      transform: `translateY(${drag.travel}px)`,
      transition: "none",
      position: "relative",
      zIndex: 20,
    };
  }
  let shift = 0;
  if (index >= drag.targetIndex && index < drag.index) shift = drag.step;
  else if (index > drag.index && index <= drag.targetIndex) shift = -drag.step;
  if (shift === 0) return undefined;
  return {
    transform: `translateY(${shift}px)`,
    transition: "transform 200ms cubic-bezier(0.22, 1, 0.36, 1)",
    position: "relative",
    zIndex: 1,
  };
}

export function ModuleSettingsDialog({
  open,
  preferences,
  onClose,
  onSave,
}: ModuleSettingsDialogProps) {
  const [draft, setDraft] = useState<ModulePreference[]>(preferences);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [saving, setSaving] = useState(false);
  const dragRef = useRef<DragState | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const rowRefs = useRef(new Map<WorkModuleKey, HTMLDivElement>());
  /** 重排前的视觉位置，用于 FLIP 动画 */
  const prevTopsRef = useRef<Map<WorkModuleKey, number> | null>(null);
  const [flipTick, setFlipTick] = useState(0);

  // 保存最新的偏好到 ref：只在打开弹窗时读取，避免打开期间后台同步重置草稿
  const preferencesRef = useRef(preferences);
  useEffect(() => {
    preferencesRef.current = preferences;
  }, [preferences]);

  // 每次打开时从已保存的偏好初始化草稿，并把隐藏模块排到末尾；
  // 弹窗打开期间偏好 prop 变化（例如后台同步返回）不重置草稿，避免丢失正在编辑的内容
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (open) {
      dragRef.current = null;
      setDrag(null);
      setSaving(false);
      setDraft(
        sortByVisibility(preferencesRef.current.map((item) => ({ ...item })))
      );
    }
  }, [open]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // FLIP：重排后让每一行从原来的位置滑动到新位置
  useLayoutEffect(() => {
    const prev = prevTopsRef.current;
    prevTopsRef.current = null;
    if (!prev || prev.size === 0) return;

    rowRefs.current.forEach((el, key) => {
      const before = prev.get(key);
      if (before === undefined) return;
      const after = el.getBoundingClientRect().top;
      const delta = before - after;
      if (Math.abs(delta) < 0.5) return;

      el.style.transition = "none";
      el.style.transform = `translateY(${delta}px)`;
      // 强制一次回流，确保起始位置生效后再过渡
      void el.offsetHeight;
      el.style.transition = "transform 260ms cubic-bezier(0.22, 1, 0.36, 1)";
      el.style.transform = "";
    });
  }, [draft, flipTick]);

  if (!open) return null;

  const visibleCount = draft.filter((item) => item.visible).length;

  /** 记录当前各行的视觉位置，并在下一次渲染后播放滑动动画 */
  const requestFlip = () => {
    const tops = new Map<WorkModuleKey, number>();
    rowRefs.current.forEach((el, key) => {
      tops.set(key, el.getBoundingClientRect().top);
    });
    prevTopsRef.current = tops;
    setFlipTick((tick) => tick + 1);
  };

  const toggleVisible = (key: WorkModuleKey) => {
    // 保存中或拖动进行中不改动顺序，避免提交的内容与界面不一致/冻结的下标失效
    if (saving || dragRef.current) return;
    requestFlip();
    setDraft((prev) =>
      sortByVisibility(
        prev.map((item) =>
          item.key === key ? { ...item, visible: !item.visible } : item
        )
      )
    );
  };

  const moveByKeyboard = (index: number, direction: -1 | 1) => {
    if (saving || dragRef.current) return;
    const item = draft[index];
    if (!item) return;
    const target = index + direction;
    const inSection = item.visible
      ? target >= 0 && target < visibleCount
      : target >= visibleCount && target < draft.length;
    if (!inSection) return;
    requestFlip();
    setDraft((prev) => moveItem(prev, index, target));
  };

  const handleHandleKeyDown = (
    event: ReactKeyboardEvent<HTMLButtonElement>,
    index: number
  ) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    moveByKeyboard(index, event.key === "ArrowUp" ? -1 : 1);
  };

  const startDrag = (
    event: ReactPointerEvent<HTMLButtonElement>,
    item: ModulePreference,
    index: number
  ) => {
    // 只响应主指针/主键（忽略右键和多余的手指），保存中不启动拖动，且同一时间只允许一个拖动
    if (saving || !event.isPrimary || event.button !== 0 || dragRef.current) return;
    const listEl = listRef.current;
    const rowEl = rowRefs.current.get(item.key);
    if (!listEl || !rowEl) return;

    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);

    // 上一轮重排动画可能还在进行，先让它立即落位：
    // 否则量到的行位置、行高和可滚动范围都是动画中间值
    rowRefs.current.forEach((el) => {
      if (!el.style.transform && !el.style.transition) return;
      el.style.transition = "none";
      el.style.transform = "";
      void el.offsetHeight;
      el.style.transition = "";
    });

    const listRect = listEl.getBoundingClientRect();
    const startScrollTop = listEl.scrollTop;
    // 记录不带拖动位移时的真实可滚动范围，自动滚动不得越过它，
    // 否则被拖行的 translateY 会撑大 scrollHeight，松手后列表整体回弹
    const maxScrollTop = Math.max(
      0,
      listEl.scrollHeight - listEl.clientHeight
    );
    const rects: DragRect[] = draft.map((it) => {
      const el = rowRefs.current.get(it.key);
      const rect = el?.getBoundingClientRect();
      return {
        key: it.key,
        top: rect ? rect.top - listRect.top + startScrollTop : 0,
        height: rect ? rect.height : rowEl.getBoundingClientRect().height,
      };
    });
    const visible = draft.filter((it) => it.visible).length;
    const step =
      rects.length > 1
        ? Math.max(rects[1].top - rects[0].top, 1)
        : (rects[0]?.height ?? 0) + ROW_GAP;

    const state: DragState = {
      key: item.key,
      index,
      startY: event.clientY,
      startScrollTop,
      maxScrollTop,
      travel: 0,
      targetIndex: index,
      pointerId: event.pointerId,
      step,
      rects,
      sectionStart: item.visible ? 0 : visible,
      sectionEnd: item.visible ? visible - 1 : draft.length - 1,
    };
    dragRef.current = state;
    setDrag(state);
  };

  const handleDragMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const current = dragRef.current;
    if (!current || event.pointerId !== current.pointerId) return;
    event.preventDefault();

    const listEl = listRef.current;
    let scrollTop = current.startScrollTop;
    if (listEl) {
      // 拖到列表上下边缘时自动滚动，方便把模块拖到可视区外；
      // 滚动范围限制在真实内容内，避免滚进被拖行撑出来的空白区
      const listRect = listEl.getBoundingClientRect();
      if (event.clientY < listRect.top + DRAG_EDGE) {
        listEl.scrollTop = Math.max(
          0,
          listEl.scrollTop - DRAG_SCROLL_STEP
        );
      } else if (event.clientY > listRect.bottom - DRAG_EDGE) {
        listEl.scrollTop = Math.min(
          current.maxScrollTop,
          listEl.scrollTop + DRAG_SCROLL_STEP
        );
      }
      scrollTop = listEl.scrollTop;
    }

    const travel =
      event.clientY - current.startY + (scrollTop - current.startScrollTop);
    const own = current.rects[current.index];
    const center = own.top + own.height / 2 + travel;

    let target = current.index;
    for (let i = 0; i < current.rects.length; i++) {
      if (i === current.index) continue;
      const rect = current.rects[i];
      const mid = rect.top + rect.height / 2;
      if (i < current.index && center < mid) target = Math.min(target, i);
      else if (i > current.index && center > mid) target = Math.max(target, i);
    }
    target = Math.max(
      current.sectionStart,
      Math.min(current.sectionEnd, target)
    );

    const next = { ...current, travel, targetIndex: target };
    dragRef.current = next;
    setDrag(next);
  };

  const finishDrag = (commit: boolean) => {
    const current = dragRef.current;
    if (!current) return;
    dragRef.current = null;

    // 把可能超出真实内容的滚动位置拉回来（例如拖动期间用第二根手指滚动过），
    // 避免移除拖动位移后列表整体回弹
    const listEl = listRef.current;
    if (listEl && listEl.scrollTop > current.maxScrollTop) {
      listEl.scrollTop = current.maxScrollTop;
    }

    // 先量取当前视觉位置，落位时平滑滑入目标位置
    requestFlip();
    setDrag(null);
    if (commit && current.targetIndex !== current.index) {
      setDraft((prev) => {
        const from = prev.findIndex((item) => item.key === current.key);
        // 顺序在拖动期间被外部改动时放弃落位，避免移动错误的模块
        if (from === -1 || from !== current.index) return prev;
        return moveItem(prev, from, current.targetIndex);
      });
    }
  };

  const handleDragEnd = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const current = dragRef.current;
    if (!current || event.pointerId !== current.pointerId) return;
    finishDrag(true);
  };

  const handleDragCancel = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const current = dragRef.current;
    if (!current || event.pointerId !== current.pointerId) return;
    finishDrag(false);
  };

  const handleSave = async () => {
    // 拖动进行中不提交：新顺序要等松手后才写入 draft
    if (saving || dragRef.current) return;
    setSaving(true);
    try {
      const ok = await onSave(draft);
      if (ok) onClose();
    } finally {
      setSaving(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={() => {
          if (!saving) onClose();
        }}
      />

      {/* Dialog card */}
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 max-h-[85vh] flex flex-col animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10">
              <LayoutGrid className="h-4 w-4 text-primary" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">
                自定义工作台
              </h2>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                已显示 {visibleCount} / {draft.length} 个模块
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            disabled={saving}
            aria-label="关闭"
            title="关闭"
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:pointer-events-none disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Module list */}
        <div
          ref={listRef}
          className="flex-1 overflow-y-auto overflow-x-hidden px-5 py-4 scroll-container"
        >
          <p className="mb-3 text-xs text-muted-foreground">
            拖动左侧把手调整顺序；关闭的模块会自动排到末尾。设置仅对当前账号生效。
          </p>
          <div className="space-y-2">
            {draft.map((item, index) => {
              const moduleDef = MODULE_BY_KEY[item.key];
              const Icon = moduleDef.icon;
              const isDragging = drag?.key === item.key;
              return (
                <div
                  key={item.key}
                  ref={(el) => {
                    if (el) rowRefs.current.set(item.key, el);
                    else rowRefs.current.delete(item.key);
                  }}
                  style={getDragStyle(drag, index)}
                  className={cn(
                    "flex items-center gap-2 rounded-lg border px-2.5 py-2 transition-colors md:px-3 md:py-2.5",
                    item.visible
                      ? "border-border/60 bg-card"
                      : "border-border/40 bg-muted/30",
                    isDragging &&
                      "z-20 border-primary/40 shadow-lg shadow-black/5"
                  )}
                >
                  {/* 拖拽把手（点击后上下拖动排序） */}
                  <button
                    type="button"
                    onPointerDown={(event) => startDrag(event, item, index)}
                    onPointerMove={handleDragMove}
                    onPointerUp={handleDragEnd}
                    onPointerCancel={handleDragCancel}
                    onLostPointerCapture={handleDragCancel}
                    onKeyDown={(event) =>
                      handleHandleKeyDown(event, index)
                    }
                    aria-label={`拖动调整${moduleDef.label}的顺序，或按上下方向键移动`}
                    aria-keyshortcuts="ArrowUp ArrowDown"
                    title="拖动排序"
                    style={{ touchAction: "none" }}
                    className={cn(
                      "flex h-9 w-9 shrink-0 cursor-grab touch-none select-none items-center justify-center rounded-md text-muted-foreground/55 transition-colors hover:bg-muted hover:text-foreground active:cursor-grabbing md:h-8 md:w-8",
                      isDragging && "cursor-grabbing text-foreground"
                    )}
                  >
                    <GripVertical className="h-4 w-4" />
                  </button>

                  <div
                    className={cn(
                      "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition-opacity",
                      moduleDef.bg,
                      item.visible ? "opacity-100" : "opacity-45"
                    )}
                  >
                    <Icon className={cn("h-4 w-4", moduleDef.color)} />
                  </div>

                  <span
                    className={cn(
                      "min-w-0 flex-1 truncate text-sm font-medium",
                      item.visible
                        ? "text-foreground"
                        : "text-muted-foreground"
                    )}
                  >
                    {moduleDef.label}
                  </span>

                  {/* 显示/隐藏开关：外层 44×44 触控区，内层保持 44×24 滑轨外观 */}
                  <button
                    type="button"
                    role="switch"
                    aria-checked={item.visible}
                    aria-label={`${item.visible ? "隐藏" : "显示"}${moduleDef.label}`}
                    onClick={() => toggleVisible(item.key)}
                    className="flex h-11 w-11 shrink-0 items-center justify-center md:h-6 md:w-11"
                  >
                    <span
                      className={cn(
                        "relative block h-6 w-11 rounded-full transition-colors duration-200",
                        item.visible
                          ? "bg-primary"
                          : "bg-muted-foreground/30"
                      )}
                    >
                      <span
                        className={cn(
                          "absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all duration-200",
                          item.visible ? "left-[22px]" : "left-0.5"
                        )}
                      />
                    </span>
                  </button>
                </div>
              );
            })}
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-2 px-5 py-3 border-t border-border shrink-0">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={saving}
            onClick={() => {
              if (saving || dragRef.current) return;
              requestFlip();
              setDraft(getDefaultModulePreferences());
            }}
          >
            <RotateCcw className="h-3.5 w-3.5 mr-1.5" />
            恢复默认
          </Button>
          <div className="flex gap-2">
            <Button
              type="button"
              variant="ghost"
              disabled={saving}
              onClick={onClose}
            >
              取消
            </Button>
            <Button
              type="button"
              disabled={saving}
              onClick={() => void handleSave()}
            >
              {saving ? "保存中…" : "保存"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
