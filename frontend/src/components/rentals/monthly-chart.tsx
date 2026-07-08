"use client";

import { useMemo } from "react";
import ReactECharts from "echarts-for-react";
import type { EChartsOption } from "echarts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { MonthlyUsageItem, MonthlyStatistics } from "@/lib/api";
import { ChevronLeft, ChevronRight, BarChart3, TrendingUp } from "lucide-react";

interface MonthlyChartProps {
  data: MonthlyUsageItem[];
  config: { electricity_price: number; cold_water_price: number; hot_water_price: number };
  statistics: MonthlyStatistics;
  loading: boolean;
  year: number;
  chartType: "usage" | "cost";
  onYearChange: (year: number) => void;
  onChartTypeChange: (type: "usage" | "cost") => void;
}

const COLORS = {
  electricity: "#f59e0b",
  coldWater: "#3b82f6",
  hotWater: "#ef4444",
};

const monthNames = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"];

function getEChartsOption(
  data: MonthlyUsageItem[],
  chartType: "usage" | "cost",
): EChartsOption {
  const months = data.map((d) => monthNames[d.month - 1]);

  const elecValues = data.map((d) =>
    chartType === "usage" ? d.electricity_usage : d.electricity_cost,
  );
  const coldValues = data.map((d) =>
    chartType === "usage" ? d.cold_water_usage : d.cold_water_cost,
  );
  const hotValues = data.map((d) =>
    chartType === "usage" ? d.hot_water_usage : d.hot_water_cost,
  );

  const isCost = chartType === "cost";

  // Stacked bar: bottom → electricity, middle → cold water, top → hot water
  const series = [
    {
      name: isCost ? "电费" : "电",
      type: "bar" as const,
      stack: "total",
      data: elecValues,
      itemStyle: { color: COLORS.electricity },
      emphasis: { focus: "series" as const },
    },
    {
      name: isCost ? "凉水费" : "凉水",
      type: "bar" as const,
      stack: "total",
      data: coldValues,
      itemStyle: { color: COLORS.coldWater },
      emphasis: { focus: "series" as const },
    },
    {
      name: isCost ? "热水费" : "热水",
      type: "bar" as const,
      stack: "total",
      data: hotValues,
      itemStyle: {
        color: COLORS.hotWater,
        borderRadius: [4, 4, 0, 0],
      },
      emphasis: { focus: "series" as const },
    },
  ];

  return {
    animation: true,
    animationDuration: 600,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      backgroundColor: "rgba(255, 255, 255, 0.97)",
      borderColor: "#d1d5db",
      borderWidth: 1,
      textStyle: { color: "#1f2937", fontSize: 13 },
      extraCssText: "box-shadow: 0 4px 16px rgba(0,0,0,0.12); border-radius: 8px; padding: 10px 14px;",
      formatter: (params: any) => {
        if (!params || !Array.isArray(params) || params.length === 0) return "";
        const dataIndex = params[0].dataIndex;
        const item = data[dataIndex];
        const isEst = item?.is_estimated;
        let html = `<div style="font-weight:600;margin-bottom:8px">${params[0].axisValue}${isEst ? ' 📊' : ''}</div>`;
        let total = 0;
        for (const p of params) {
          const unit = isCost
            ? "元"
            : p.seriesName === "电"
              ? "度"
              : "吨";
          const val = Number(p.value);
          total += val;
          html += `<div style="display:flex;align-items:center;gap:6px;line-height:1.8">
            <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${p.color}"></span>
            ${p.seriesName}: ${val.toFixed(1)} ${unit}
          </div>`;
        }
        html += `<div style="margin-top:6px;padding-top:6px;border-top:1px solid #e5e7eb;font-weight:600">
          合计: ${total.toFixed(1)} ${isCost ? "元" : (chartType === "usage" ? "" : "")}
        </div>`;
        if (isEst) {
          html += `<div style="margin-top:4px;font-size:11px;color:#f59e0b">⚠ 基于日均速率估算（${item.days_covered}/${item.days_in_month}天有数据）</div>`;
        }
        return html;
      },
    },
    legend: {
      bottom: 0,
      textStyle: {
        fontSize: 12,
        color: "hsl(var(--muted-foreground))",
      },
      itemWidth: 12,
      itemHeight: 12,
      itemGap: 20,
    },
    grid: {
      left: 0,
      right: 8,
      top: 8,
      bottom: 36,
      containLabel: true,
    },
    xAxis: {
      type: "category",
      data: months,
      axisLine: { lineStyle: { color: "hsl(var(--border))" } },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 12,
        color: "hsl(var(--muted-foreground))",
      },
    },
    yAxis: {
      type: "value",
      axisLabel: {
        fontSize: 12,
        color: "hsl(var(--muted-foreground))",
        formatter: isCost ? "¥{value}" : "{value}",
      },
      splitLine: {
        lineStyle: {
          color: "hsl(var(--border) / 0.4)",
          type: "dashed",
        },
      },
    },
    series,
  };
}

export function MonthlyChart({
  data,
  config,
  statistics,
  loading,
  year,
  chartType,
  onYearChange,
  onChartTypeChange,
}: MonthlyChartProps) {
  const option = useMemo(() => getEChartsOption(data, chartType), [data, chartType]);

  const s = statistics;

  return (
    <Card className="card-hover overflow-hidden">
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold">
          <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900/30">
            <BarChart3 className="h-4 w-4 text-amber-500" />
          </div>
          月度统计
        </CardTitle>
        <div className="flex items-center gap-1">
          <Button
            size="sm"
            variant={chartType === "usage" ? "default" : "outline"}
            onClick={() => onChartTypeChange("usage")}
            className="h-8 rounded-lg text-xs font-medium px-2"
          >
            用量
          </Button>
          <Button
            size="sm"
            variant={chartType === "cost" ? "default" : "outline"}
            onClick={() => onChartTypeChange("cost")}
            className="h-8 rounded-lg text-xs font-medium px-2"
          >
            花费
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {/* Year navigation */}
        <div className="flex items-center justify-between mb-4">
          <Button variant="ghost" size="sm" onClick={() => onYearChange(year - 1)} className="h-8 px-2">
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <span className="text-sm font-semibold text-foreground">{year}年</span>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onYearChange(year + 1)}
            disabled={year >= new Date().getFullYear()}
            className="h-8 px-2"
          >
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>

        {/* Summary cards — using backend statistics (shown when data exists) */}
        {!loading && data.length > 0 && (
          <div className="grid grid-cols-4 gap-3 mb-4">
            <div className="bg-amber-50 dark:bg-amber-950/20 rounded-lg p-3 text-center">
              <p className="text-[10px] text-amber-600 dark:text-amber-400 font-medium">年用电</p>
              <p className="text-sm font-bold text-foreground mt-0.5">{s.yearly_electricity_usage.toFixed(0)}度</p>
            </div>
            <div className="bg-blue-50 dark:bg-blue-950/20 rounded-lg p-3 text-center">
              <p className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">年凉水</p>
              <p className="text-sm font-bold text-foreground mt-0.5">{s.yearly_cold_water_usage.toFixed(0)}吨</p>
            </div>
            <div className="bg-red-50 dark:bg-red-950/20 rounded-lg p-3 text-center">
              <p className="text-[10px] text-red-600 dark:text-red-400 font-medium">年热水</p>
              <p className="text-sm font-bold text-foreground mt-0.5">{s.yearly_hot_water_usage.toFixed(0)}吨</p>
            </div>
            <div className="bg-green-50 dark:bg-green-950/20 rounded-lg p-3 text-center">
              <p className="text-[10px] text-green-600 dark:text-green-400 font-medium">年总费用</p>
              <p className="text-sm font-bold text-foreground mt-0.5">¥{s.yearly_total_cost.toFixed(0)}</p>
            </div>
          </div>
        )}

        {/* Chart container — always rendered with fixed dims to avoid ECharts init on 0-size DOM */}
        <div className="relative w-full" style={{ height: 280, minHeight: 280 }}>
          {/* Loading overlay */}
          {loading && (
            <div className="absolute inset-0 rounded-lg shimmer bg-muted/30 flex items-center justify-center z-10">
              <p className="text-sm text-muted-foreground">加载中...</p>
            </div>
          )}

          {/* Empty overlay */}
          {!loading && data.length === 0 && (
            <div className="absolute inset-0 flex items-center justify-center z-10">
              <div className="text-center">
                <TrendingUp className="h-8 w-8 text-muted-foreground/25 mx-auto mb-2" />
                <p className="text-sm text-muted-foreground">暂无{year}年数据</p>
                <p className="text-xs text-muted-foreground/60 mt-1">添加抄表记录后即可查看图表</p>
              </div>
            </div>
          )}

          {/* ECharts — always mounted when not loading to keep DOM stable */}
          {!loading && data.length > 0 && (
            <ReactECharts
              option={option}
              style={{ height: 280, width: "100%" }}
              notMerge
              lazyUpdate
              opts={{ renderer: "svg" }}
            />
          )}
        </div>

        {/* Price info */}
        {!loading && data.length > 0 && (
          <div className="mt-3 text-center text-[10px] text-muted-foreground">
            单价：电 {config.electricity_price}元/度 · 凉水 {config.cold_water_price}元/吨 · 热水 {config.hot_water_price}元/吨
            {data.some((d) => d.is_estimated) && (
              <span className="ml-2 text-amber-500">| 📊 含估算月份</span>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
