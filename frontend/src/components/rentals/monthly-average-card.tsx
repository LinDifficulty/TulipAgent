"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Calculator } from "lucide-react";
import { MonthlyUsageItem } from "@/lib/api";

interface MonthlyAverageCardProps {
  data: MonthlyUsageItem[];
  config: { electricity_price: number; cold_water_price: number; hot_water_price: number };
}

export function MonthlyAverageCard({ data, config }: MonthlyAverageCardProps) {
  const today = new Date();
  const nowYear = today.getFullYear();
  const nowMonth = today.getMonth() + 1;
  const nowDay = today.getDate();

  let avgElectricity = 0;
  let avgColdWater = 0;
  let avgHotWater = 0;
  let avgCost = 0;
  let estimatedMonth = "";

  if (data.length > 0) {
    let totalElec = 0;
    let totalCold = 0;
    let totalHot = 0;
    let totalCost = 0;

    for (const item of data) {
      let elec = item.electricity_usage;
      let cold = item.cold_water_usage;
      let hot = item.hot_water_usage;
      let cost = item.total_cost;

      if (item.year === nowYear && item.month === nowMonth) {
        const daysInMonth = new Date(nowYear, nowMonth, 0).getDate();
        if (nowDay < daysInMonth && nowDay > 0) {
          const ratio = daysInMonth / nowDay;
          elec = item.electricity_usage * ratio;
          cold = item.cold_water_usage * ratio;
          hot = item.hot_water_usage * ratio;
          cost = item.total_cost * ratio;
          estimatedMonth = `${nowMonth}月（已过${nowDay}/${daysInMonth}天，按比例估算）`;
        }
      }

      totalElec += elec;
      totalCold += cold;
      totalHot += hot;
      totalCost += cost;
    }

    const n = data.length;
    avgElectricity = totalElec / n;
    avgColdWater = totalCold / n;
    avgHotWater = totalHot / n;
    avgCost = totalCost / n;
  }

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
            ⚡ {estimatedMonth}
          </span>
        )}
      </CardHeader>
      <CardContent>
        {data.length === 0 ? (
          <div className="text-center py-4">
            <p className="text-sm text-muted-foreground">暂无数据</p>
            <p className="text-xs text-muted-foreground/60 mt-1">添加抄表记录后即可查看月均统计</p>
          </div>
        ) : (
          <div className="grid grid-cols-4 gap-3">
            <div className="bg-amber-50/80 dark:bg-amber-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-amber-600 dark:text-amber-400 font-medium">月均电</p>
              <p className="text-base font-bold text-foreground mt-1">
                {avgElectricity.toFixed(1)}<span className="text-[10px] font-normal text-muted-foreground"> 度</span>
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                ¥{(avgElectricity * config.electricity_price).toFixed(1)}
              </p>
            </div>
            <div className="bg-blue-50/80 dark:bg-blue-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">月均凉水</p>
              <p className="text-base font-bold text-foreground mt-1">
                {avgColdWater.toFixed(1)}<span className="text-[10px] font-normal text-muted-foreground"> 吨</span>
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                ¥{(avgColdWater * config.cold_water_price).toFixed(1)}
              </p>
            </div>
            <div className="bg-red-50/80 dark:bg-red-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-red-600 dark:text-red-400 font-medium">月均热水</p>
              <p className="text-base font-bold text-foreground mt-1">
                {avgHotWater.toFixed(1)}<span className="text-[10px] font-normal text-muted-foreground"> 吨</span>
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                ¥{(avgHotWater * config.hot_water_price).toFixed(1)}
              </p>
            </div>
            <div className="bg-green-50/80 dark:bg-green-950/15 rounded-lg p-3 text-center">
              <p className="text-[10px] text-green-600 dark:text-green-400 font-medium">月均总费</p>
              <p className="text-base font-bold text-foreground mt-1">
                ¥{avgCost.toFixed(1)}
              </p>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                共{data.length}个月
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
