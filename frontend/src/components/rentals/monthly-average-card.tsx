"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Calculator } from "lucide-react";
import { MonthlyStatistics } from "@/lib/api";

interface MonthlyAverageCardProps {
  statistics: MonthlyStatistics;
  estimatedMonth?: string;
}

export function MonthlyAverageCard({ statistics, estimatedMonth }: MonthlyAverageCardProps) {
  const s = statistics;

  return (
    <Card className="card-hover overflow-hidden">
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold">
          <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-violet-100 dark:bg-violet-900/30">
            <Calculator className="h-4 w-4 text-violet-500" />
          </div>
          月均统计
        </CardTitle>
        {estimatedMonth && (
          <span className="text-[10px] text-amber-600 dark:text-amber-400 bg-amber-100 dark:bg-amber-900/20 px-2 py-0.5 rounded-full font-medium">
            📊 {estimatedMonth}
          </span>
        )}
      </CardHeader>
      <CardContent>
        {s.total_months === 0 ? (
          <div className="text-center py-4">
            <p className="text-sm text-muted-foreground">暂无数据</p>
            <p className="text-xs text-muted-foreground/60 mt-1">添加抄表记录后即可查看月均统计</p>
          </div>
        ) : (
          <div className="grid grid-cols-4 gap-3">
            <div className="bg-amber-50/80 dark:bg-amber-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-amber-600 dark:text-amber-400 font-medium">月均电</p>
              <p className="text-base font-bold text-foreground mt-1">
                {s.avg_electricity_usage.toFixed(1)}<span className="text-[10px] font-normal text-muted-foreground"> 度</span>
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                ¥{s.avg_electricity_cost.toFixed(1)}
              </p>
            </div>
            <div className="bg-blue-50/80 dark:bg-blue-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">月均凉水</p>
              <p className="text-base font-bold text-foreground mt-1">
                {s.avg_cold_water_usage.toFixed(1)}<span className="text-[10px] font-normal text-muted-foreground"> 吨</span>
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                ¥{s.avg_cold_water_cost.toFixed(1)}
              </p>
            </div>
            <div className="bg-red-50/80 dark:bg-red-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-red-600 dark:text-red-400 font-medium">月均热水</p>
              <p className="text-base font-bold text-foreground mt-1">
                {s.avg_hot_water_usage.toFixed(1)}<span className="text-[10px] font-normal text-muted-foreground"> 吨</span>
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                ¥{s.avg_hot_water_cost.toFixed(1)}
              </p>
            </div>
            <div className="bg-green-50/80 dark:bg-green-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-green-600 dark:text-green-400 font-medium">月均总费</p>
              <p className="text-base font-bold text-foreground mt-1">
                ¥{s.avg_total_cost.toFixed(1)}
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                共{s.total_months}个月
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
