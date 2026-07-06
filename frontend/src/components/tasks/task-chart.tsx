"use client";

import { useMemo } from "react";
import ReactECharts from "echarts-for-react";
import type { EChartsOption } from "echarts";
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

function toTs(dateStr: string): number {
  return new Date(dateStr + "T00:00:00").getTime();
}

function formatMD(ts: number): string {
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function formatFull(ts: number): string {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function getEChartsOption(tasks: TaskData[]): EChartsOption {
  // Return a minimal valid chart to prevent ECharts internal errors ("getRawIndex" on undefined)
  if (tasks.length === 0) {
    return {
      xAxis: { type: "time" },
      yAxis: { type: "category", data: [] },
      series: [],
    };
  }

  const todayStr = (() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  })();
  const todayTs = toTs(todayStr);

  // Sort newest first for display (inverse Y = top-down)
  const sorted = [...tasks].sort((a, b) => b.start_date.localeCompare(a.start_date));

  // Build data entries: [startTs, yIndex, endTs, progressPct, priority]
  let minTs = Infinity;
  let maxTs = -Infinity;

  const barData: Array<{
    name: string;
    value: [number, number, number, number, string];
    content: string;
    endDate: string | null | undefined;
  }> = [];

  sorted.forEach((t, i) => {
    const startTs = toTs(t.start_date);
    const endTs = t.end_date ? toTs(t.end_date) : todayTs;
    const effEndTs = Math.max(endTs, startTs + 86400000);

    if (startTs < minTs) minTs = startTs;
    if (effEndTs > maxTs) maxTs = effEndTs;

    barData.push({
      name: t.content,
      value: [startTs, i, effEndTs, t.progress, t.priority],
      content: t.content,
      endDate: t.end_date,
    });
  });

  // 时间范围：往前两周，往后自适应（最远任务 + 3 天余量）
  const twoWeeksAgo = todayTs - 14 * 86400000;
  minTs = Math.min(minTs, twoWeeksAgo) - 86400000;
  // 往后：至少覆盖到今天 + 3 天，再按最远任务自适应扩展
  const minForward = todayTs + 3 * 86400000;
  maxTs = Math.max(maxTs, minForward) + 86400000;

  const taskNames = sorted.map((t) =>
    t.content.length > 18 ? t.content.slice(0, 16) + "…" : t.content
  );

  return {
    animation: true,
    animationDuration: 600,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "item",
      backgroundColor: "rgba(255, 255, 255, 0.97)",
      borderColor: "#d1d5db",
      borderWidth: 1,
      textStyle: { color: "#1f2937", fontSize: 13 },
      extraCssText: "box-shadow: 0 4px 16px rgba(0,0,0,0.12); border-radius: 8px; padding: 10px 14px;",
      formatter: (params: any) => {
        const data = params.data;
        if (!data?.value) return "";
        const start = formatFull(data.value[0]);
        const endTs = data.value[2];
        const isOngoing = endTs >= todayTs - 86400000 && !data.endDate;
        const end = isOngoing ? "至今" : formatFull(endTs);
        const durationDays = Math.max(1, Math.round((endTs - data.value[0]) / 86400000) + 1);
        const pri = PRIORITY_LABELS[data.value[4]] || data.value[4];
        return `<div style="font-weight:600;margin-bottom:6px">${data.name}</div>
          <div style="line-height:1.8;font-size:12px">
            开始: ${start}<br/>
            结束: ${end}<br/>
            持续: ${durationDays} 天<br/>
            优先级: ${pri}<br/>
            进度: ${data.value[3]}%
          </div>`;
      },
    },
    legend: {
      bottom: 0,
      textStyle: { fontSize: 12, color: "hsl(var(--muted-foreground))" },
      itemWidth: 12,
      itemHeight: 12,
      itemGap: 20,
      data: [
        { name: "已完成", itemStyle: { color: "#6366f1" } },
        { name: "待完成", itemStyle: { color: "#e5e7eb" } },
      ],
    },
    grid: {
      left: 4,
      right: 16,
      top: 8,
      bottom: 36,
      containLabel: true,
    },
    xAxis: {
      type: "time",
      min: minTs,
      max: maxTs,
      axisLine: { lineStyle: { color: "hsl(var(--border))" } },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 11,
        color: "hsl(var(--muted-foreground))",
        formatter: (value: number) => formatMD(value),
      },
      splitLine: {
        lineStyle: { color: "hsl(var(--border) / 0.3)", type: "dashed" },
      },
    },
    yAxis: {
      type: "category",
      data: taskNames,
      inverse: true,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 12,
        color: "hsl(var(--foreground))",
        width: 130,
        overflow: "truncate",
      },
    },
    series: [
      // Full duration bar (gray background)
      {
        name: "待完成",
        type: "custom",
        renderItem: (_params: any, api: any) => {
          const yIdx = api.value(1);
          const startCoord = api.coord([api.value(0), yIdx]);
          const endCoord = api.coord([api.value(2), yIdx]);
          const size = api.size([0, 1]);
          const barH = Math.max(6, size[1] * 0.5);
          const y = startCoord[1] - barH / 2;
          const w = Math.max(endCoord[0] - startCoord[0], 4);
          return {
            type: "rect",
            shape: { x: startCoord[0], y, width: w, height: barH },
            style: { fill: "#e5e7eb", rx: 6, ry: 6 },
          };
        },
        data: barData.map((d) => ({
          name: d.name,
          value: d.value,
          content: d.content,
          endDate: d.endDate,
        })),
        clip: true,
        z: 1,
        encode: { x: [0, 2], y: 1 },
      },
      // Progress overlay bar (colored)
      {
        name: "已完成",
        type: "custom",
        renderItem: (_params: any, api: any) => {
          const yIdx = api.value(1);
          const startCoord = api.coord([api.value(0), yIdx]);
          const endCoord = api.coord([api.value(2), yIdx]);
          const size = api.size([0, 1]);
          const barH = Math.max(6, size[1] * 0.5);
          const y = startCoord[1] - barH / 2;
          const totalW = endCoord[0] - startCoord[0];
          const pct = (api.value(3) as number) || 0;
          const progW = Math.max((totalW * pct) / 100, pct > 0 ? 3 : 0);
          const pri = (api.value(4) as string) || "medium";
          const color = PRIORITY_COLORS[pri] || PRIORITY_COLORS.medium;
          return {
            type: "rect",
            shape: {
              x: startCoord[0],
              y,
              width: progW,
              height: barH,
            },
            style: {
              fill: color,
              rx: pct >= 100 ? 6 : 0,
              ry: pct >= 100 ? 6 : 0,
            },
          };
        },
        data: barData.map((d) => ({
          name: d.name,
          value: d.value,
          content: d.content,
          endDate: d.endDate,
        })),
        clip: true,
        z: 2,
        encode: { x: [0, 2], y: 1 },
      },
    ],
  };
}

export function TaskChart({ tasks, loading }: TaskChartProps) {
  const safeTasks = Array.isArray(tasks) ? tasks : [];
  const option = useMemo(() => getEChartsOption(safeTasks), [safeTasks]);

  const chartHeight = safeTasks.length === 0 ? 280 : Math.max(280, Math.min(safeTasks.length * 44 + 48, 520));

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
          <div style={{ height: chartHeight, minHeight: 280, width: "100%" }}>
            <ReactECharts
              option={option}
              style={{ height: chartHeight, width: "100%" }}
              notMerge
              lazyUpdate
              opts={{ renderer: "svg" }}
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
