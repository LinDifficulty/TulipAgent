"use client";

import { useMemo } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { TaskData } from "@/lib/api";
import { BarChart3, TrendingUp } from "lucide-react";

interface TaskChartProps {
  tasks: TaskData[];
  loading: boolean;
}

const PRIORITY_COLORS: Record<string, string> = {
  high: "#ef4444",
  medium: "#f59e0b",
  low: "#22c55e",
};

const PRIORITY_LABELS: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};

const PRIORITY_BG: Record<string, string> = {
  high: "bg-red-100 dark:bg-red-900/40",
  medium: "bg-amber-100 dark:bg-amber-900/40",
  low: "bg-emerald-100 dark:bg-emerald-900/40",
};

const PRIORITY_TEXT: Record<string, string> = {
  high: "text-red-600 dark:text-red-400",
  medium: "text-amber-600 dark:text-amber-400",
  low: "text-emerald-600 dark:text-emerald-400",
};

const PRIORITY_BAR_BG: Record<string, string> = {
  high: "bg-red-500",
  medium: "bg-amber-500",
  low: "bg-emerald-500",
};

function toTs(dateStr: string): number {
  return new Date(dateStr + "T00:00:00").getTime();
}

function formatMD(ts: number): string {
  const d = new Date(ts);
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}

function formatFull(ts: number): string {
  const d = new Date(ts);
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`;
}

function formatShort(ts: number): string {
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

export interface TimelineItem {
  task: TaskData;
  startTs: number;
  endTs: number;
  leftPct: number;
  widthPct: number;
  durationDays: number;
  endLabel: string;
}

export function buildTimelineItems(tasks: TaskData[]): {
  items: TimelineItem[];
  minTs: number;
  maxTs: number;
  totalRange: number;
} {
  const todayStr = (() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  })();
  const todayTs = toTs(todayStr);

  // Parse all tasks
  const parsed = tasks.map((t) => {
    const startTs = toTs(t.start_date);
    const endTs = t.end_date ? toTs(t.end_date) : todayTs;
    const effEndTs = Math.max(endTs, startTs + 86400000);
    const durationDays = Math.max(1, Math.round((effEndTs - startTs) / 86400000) + 1);
    const endLabel = t.end_date ? formatShort(endTs) : "至今";
    return { task: t, startTs, endTs: effEndTs, durationDays, endLabel };
  });

  // Global time range: 2 weeks before today, extends to latest task + 3 days
  let minTs = Math.min(...parsed.map((p) => p.startTs));
  let maxTs = Math.max(...parsed.map((p) => p.endTs));
  const twoWeeksAgo = todayTs - 14 * 86400000;
  minTs = Math.min(minTs, twoWeeksAgo) - 86400000;
  const minForward = todayTs + 3 * 86400000;
  maxTs = Math.max(maxTs, minForward) + 86400000;

  // Guard against degenerate range (all tasks on same day)
  if (maxTs - minTs < 7 * 86400000) {
    const mid = (minTs + maxTs) / 2;
    minTs = mid - 4 * 86400000;
    maxTs = mid + 4 * 86400000;
  }

  const totalRange = maxTs - minTs;

  // Sort newest first (matching current behavior)
  const sorted = [...parsed].sort((a, b) => b.startTs - a.startTs);

  const items: TimelineItem[] = sorted.map(({ task, startTs, endTs, durationDays, endLabel }) => ({
    task,
    startTs,
    endTs,
    leftPct: Math.max(0, ((startTs - minTs) / totalRange) * 100),
    widthPct: Math.max(1, Math.min(((endTs - startTs) / totalRange) * 100, 100)),
    durationDays,
    endLabel,
  }));

  return { items, minTs, maxTs, totalRange };
}

export function TaskChart({ tasks, loading }: TaskChartProps) {
  const safeTasks = Array.isArray(tasks) ? tasks : [];

  const { items } = useMemo(() => buildTimelineItems(safeTasks), [safeTasks]);

  return (
    <Card className="card-hover overflow-hidden">
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold">
          <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-100 dark:bg-blue-900/30">
            <BarChart3 className="h-4 w-4 text-blue-500" />
          </div>
          任务时间线
        </CardTitle>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="h-[280px] rounded-lg shimmer bg-muted/30 flex items-center justify-center">
            <p className="text-sm text-muted-foreground">加载中...</p>
          </div>
        ) : safeTasks.length === 0 ? (
          <div className="h-[280px] flex items-center justify-center">
            <div className="text-center">
              <TrendingUp className="h-8 w-8 text-muted-foreground/25 mx-auto mb-2" />
              <p className="text-sm text-muted-foreground">暂无工作任务</p>
              <p className="text-xs text-muted-foreground/60 mt-1">添加任务后即可查看时间线图表</p>
            </div>
          </div>
        ) : (
          <>
            {/* ===== DESKTOP LAYOUT: md+ ===== */}
            <div className="hidden md:block">
              {/* Column header */}
              <div className="flex items-center gap-3 pb-2.5 mb-1 border-b border-border/60">
                <div className="w-7 shrink-0" />
                <span className="text-[11px] text-muted-foreground font-medium shrink-0" style={{ width: 120 }}>
                  任务
                </span>
                <div className="flex-1">
                  <span className="text-[11px] text-muted-foreground font-medium">时间线</span>
                </div>
                <span className="text-[11px] text-muted-foreground font-medium shrink-0 w-[104px] text-right">
                  日期
                </span>
                <span className="text-[11px] text-muted-foreground font-medium shrink-0 w-9 text-right">
                  进度
                </span>
              </div>

              {/* Task rows */}
              <div
                className="overflow-y-auto"
                style={{ maxHeight: Math.max(280, Math.min(safeTasks.length * 44 + 48, 520)) - 40 }}
              >
                {items.map(({ task, startTs, endTs, leftPct, widthPct, durationDays, endLabel }, idx) => {
                  const priColor = PRIORITY_COLORS[task.priority] || PRIORITY_COLORS.medium;
                  const priBg = PRIORITY_BG[task.priority] || PRIORITY_BG.medium;
                  const priText = PRIORITY_TEXT[task.priority] || PRIORITY_TEXT.medium;

                  return (
                    <div
                      key={task.id}
                      className="flex items-center gap-3 py-2.5 border-b border-border/30 last:border-0 animate-fade-in-up"
                      style={{ animationDelay: `${idx * 60}ms` }}
                    >
                      {/* Priority badge */}
                      <div
                        className={`flex items-center justify-center w-7 h-7 rounded-md shrink-0 ${priBg}`}
                      >
                        <span className={`text-[10px] font-bold ${priText}`}>
                          {PRIORITY_LABELS[task.priority] || task.priority}
                        </span>
                      </div>

                      {/* Task name */}
                      <span
                        className="text-sm text-foreground truncate shrink-0"
                        style={{ width: 120 }}
                        title={task.content}
                      >
                        {task.content}
                      </span>

                      {/* Timeline track */}
                      <div className="flex-1 relative group" style={{ height: 24 }}>
                        {/* Gray full-duration bar */}
                        <div
                          className="absolute rounded-full bg-gray-200 dark:bg-gray-700"
                          style={{
                            left: `${leftPct}%`,
                            width: `${widthPct}%`,
                            height: 10,
                            top: "50%",
                            transform: "translateY(-50%)",
                            minWidth: 4,
                          }}
                        />
                        {/* Colored progress overlay */}
                        <div
                          className="absolute rounded-full"
                          style={{
                            left: `${leftPct}%`,
                            width: `${Math.max(widthPct * (task.progress / 100), task.progress > 0 ? 0.5 : 0)}%`,
                            height: 10,
                            top: "50%",
                            transform: "translateY(-50%)",
                            backgroundColor: priColor,
                            borderRadius:
                              task.progress >= 100 ? "9999px" : "9999px 0 0 9999px",
                            minWidth: task.progress > 0 ? 3 : 0,
                          }}
                        />

                        {/* Tooltip */}
                        <div
                          className="
                            absolute bottom-full left-1/2 -translate-x-1/2 mb-2 z-50
                            bg-white dark:bg-gray-900 text-foreground
                            border border-border rounded-lg shadow-lg
                            px-3 py-2 text-xs leading-relaxed
                            opacity-0 pointer-events-none
                            group-hover:opacity-100 group-hover:pointer-events-auto
                            transition-opacity duration-200
                            whitespace-nowrap
                          "
                        >
                          <p className="font-semibold mb-1.5">{task.content}</p>
                          <p>开始: {formatFull(startTs)}</p>
                          <p>结束: {task.end_date ? formatFull(endTs) : "至今"}</p>
                          <p>持续: {durationDays} 天</p>
                          <p>优先级: {PRIORITY_LABELS[task.priority] || task.priority}</p>
                          <p>进度: {task.progress}%</p>
                        </div>
                      </div>

                      {/* Date range */}
                      <span className="text-xs text-muted-foreground shrink-0 w-[104px] text-right tabular-nums">
                        {formatShort(startTs)} → {endLabel}
                      </span>

                      {/* Progress */}
                      <span className="text-xs font-semibold text-foreground shrink-0 w-9 text-right tabular-nums">
                        {task.progress}%
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* ===== MOBILE LAYOUT: <md ===== */}
            <div className="md:hidden space-y-2.5">
              {items.map(({ task, startTs, endTs, leftPct, widthPct, durationDays, endLabel }, idx) => {
                const priColor = PRIORITY_COLORS[task.priority] || PRIORITY_COLORS.medium;
                const priBg = PRIORITY_BG[task.priority] || PRIORITY_BG.medium;
                const priText = PRIORITY_TEXT[task.priority] || PRIORITY_TEXT.medium;
                const priBarBg = PRIORITY_BAR_BG[task.priority] || PRIORITY_BAR_BG.medium;

                return (
                  <div
                    key={task.id}
                    className="border border-border/50 rounded-lg p-3 animate-fade-in-up"
                    style={{ animationDelay: `${idx * 60}ms` }}
                  >
                    {/* Header: priority badge + task name */}
                    <div className="flex items-center gap-2 mb-2.5">
                      <div
                        className={`flex items-center justify-center w-6 h-6 rounded shrink-0 ${priBg}`}
                      >
                        <span className={`text-[10px] font-bold ${priText}`}>
                          {PRIORITY_LABELS[task.priority] || task.priority}
                        </span>
                      </div>
                      <span className="text-sm font-medium text-foreground leading-snug flex-1 min-w-0">
                        {task.content}
                      </span>
                      <span className="text-xs font-semibold text-foreground tabular-nums shrink-0">
                        {task.progress}%
                      </span>
                    </div>

                    {/* Full date display — the core mobile fix */}
                    <div className="flex flex-col gap-0.5 mb-2.5 text-xs text-muted-foreground">
                      <div className="flex items-center gap-1.5">
                        <span className="text-muted-foreground/60 w-8 shrink-0">开始</span>
                        <span className="text-foreground font-medium">
                          {formatFull(startTs)}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="text-muted-foreground/60 w-8 shrink-0">结束</span>
                        <span className="text-foreground font-medium">
                          {task.end_date ? formatFull(endTs) : "至今"}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="text-muted-foreground/60 w-8 shrink-0">持续</span>
                        <span>{durationDays} 天</span>
                      </div>
                    </div>

                    {/* Mini timeline bar */}
                    <div className="relative h-3 rounded-full bg-gray-200 dark:bg-gray-700 mb-2.5 overflow-hidden">
                      <div
                        className={`absolute inset-y-0 left-0 rounded-full opacity-25 ${priBarBg}`}
                        style={{
                          left: `${leftPct}%`,
                          width: `${widthPct}%`,
                        }}
                      />
                      <div
                        className={`absolute inset-y-0 left-0 rounded-full ${priBarBg}`}
                        style={{
                          left: `${leftPct}%`,
                          width: `${Math.max(widthPct * (task.progress / 100), task.progress > 0 ? 0.5 : 0)}%`,
                        }}
                      />
                    </div>

                    {/* Date range compact */}
                    <div className="flex items-center gap-2 text-xs text-muted-foreground">
                      <span>{formatShort(startTs)}</span>
                      <span className="text-muted-foreground/40">→</span>
                      <span>{endLabel}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
