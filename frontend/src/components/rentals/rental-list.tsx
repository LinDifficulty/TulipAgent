"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { createPortal } from "react-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Plus, Trash2, Calendar, Pencil, Zap, Droplets, Thermometer, Home, X } from "lucide-react";
import { getMeterReadings, deleteMeterReading, MeterReadingData, getMonthlyRentalSummary, MonthlyUsageItem, MonthlyStatistics } from "@/lib/api";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { MeterReadingDialog } from "./meter-reading-dialog";
import { MonthlyChart } from "./monthly-chart";
import { MonthlyAverageCard } from "./monthly-average-card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ShareInfoSection } from "@/components/ui/share-info-section";

export function RentalList() {
  const [readings, setReadings] = useState<MeterReadingData[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editData, setEditData] = useState<MeterReadingData | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [detailReading, setDetailReading] = useState<MeterReadingData | null>(null);

  // Monthly summary state (lifted up for MonthlyAverageCard + MonthlyChart)
  const [summaryData, setSummaryData] = useState<MonthlyUsageItem[]>([]);
  const [summaryConfig, setSummaryConfig] = useState({ electricity_price: 1.0, cold_water_price: 10.0, hot_water_price: 15.0 });
  const [summaryStatistics, setSummaryStatistics] = useState<MonthlyStatistics>({
    total_months: 0, avg_electricity_usage: 0, avg_electricity_cost: 0,
    avg_cold_water_usage: 0, avg_cold_water_cost: 0,
    avg_hot_water_usage: 0, avg_hot_water_cost: 0, avg_total_cost: 0,
    yearly_electricity_usage: 0, yearly_cold_water_usage: 0,
    yearly_hot_water_usage: 0, yearly_total_cost: 0,
  });
  const [summaryEstimatedMonth, setSummaryEstimatedMonth] = useState<string | undefined>(undefined);
  const [summaryLoading, setSummaryLoading] = useState(true);
  const [summaryYear, setSummaryYear] = useState(new Date().getFullYear());
  const [chartType, setChartType] = useState<"usage" | "cost">("cost");

  const loadSummary = useCallback(async (year: number) => {
    try {
      setSummaryLoading(true);
      const result = await getMonthlyRentalSummary(year);
      setSummaryData(result.months);
      setSummaryConfig(result.config);
      setSummaryStatistics(result.statistics);
      setSummaryEstimatedMonth(result.estimated_month);
    } catch (error) {
      console.error("加载水电汇总失败:", error);
    } finally {
      setSummaryLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSummary(summaryYear);
  }, [loadSummary, summaryYear]);

  const loadReadings = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getMeterReadings({ limit: 200 });
      setReadings(data);
    } catch (error) {
      console.error("加载抄表记录失败:", error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadReadings();
  }, [loadReadings]);

  useDataChangeListener("rentals", () => {
    loadReadings();
    loadSummary(summaryYear);
  });

  // 计算每条抄表记录相对上次的增量
  const deltaMap = useMemo(() => {
    const map = new Map<number, { elec: number; cold: number; hot: number }>();
    if (readings.length < 2) return map;

    // 按日期升序排列，以找到每条记录的上一次读数
    const sorted = [...readings].sort((a, b) => a.reading_date.localeCompare(b.reading_date));

    for (let i = 1; i < sorted.length; i++) {
      const curr = sorted[i];
      const prev = sorted[i - 1];
      map.set(curr.id, {
        elec: +(curr.electricity_reading - prev.electricity_reading).toFixed(1),
        cold: +(curr.cold_water_reading - prev.cold_water_reading).toFixed(1),
        hot: +(curr.hot_water_reading - prev.hot_water_reading).toFixed(1),
      });
    }

    return map;
  }, [readings]);

  const refreshAll = () => {
    loadReadings();
    loadSummary(summaryYear);
  };

  const handleCreated = (reading: MeterReadingData) => {
    setReadings((prev) => [reading, ...prev]);
    loadSummary(summaryYear);
    emitDataChange("rentals");
  };

  const handleUpdated = (reading: MeterReadingData) => {
    setReadings((prev) => prev.map((r) => (r.id === reading.id ? reading : r)));
    loadSummary(summaryYear);
    emitDataChange("rentals");
  };

  const handleStartEdit = (reading: MeterReadingData) => {
    setEditData(reading);
    setDialogOpen(true);
  };

  const handleDelete = async (id: number) => {
    setConfirmDeleteId(id);
  };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setConfirmDeleteId(null);
    try {
      await deleteMeterReading(id);
      setReadings((prev) => prev.filter((r) => r.id !== id));
      loadSummary(summaryYear);
      emitDataChange("rentals");
    } catch (error) {
      console.error("删除抄表记录失败:", error);
    }
  };

  const formatDate = (dateStr: string) => {
    const date = new Date(dateStr + "T00:00:00");
    return date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit", weekday: "short" });
  };

  return (
    <div className="space-y-4">
      {/* Monthly average — top of page */}
      <MonthlyAverageCard statistics={summaryStatistics} estimatedMonth={summaryEstimatedMonth} />

      {/* Monthly chart */}
      <MonthlyChart
        data={summaryData}
        config={summaryConfig}
        statistics={summaryStatistics}
        loading={summaryLoading}
        year={summaryYear}
        chartType={chartType}
        onYearChange={setSummaryYear}
        onChartTypeChange={setChartType}
      />

      {/* Readings list */}
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900/30">
              <Home className="h-4 w-4 text-amber-500" />
            </div>
            抄表记录
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Button
            size="sm"
            onClick={() => { setEditData(null); setDialogOpen(true); }}
            className="h-9 w-full rounded-lg text-xs font-medium mb-4 gap-1"
          >
            <Plus className="h-3.5 w-3.5" />
            添加抄表记录
          </Button>

          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-16 rounded-lg shimmer bg-muted/30" />
              ))}
            </div>
          ) : readings.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <Zap className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">暂无抄表记录</p>
              <p className="text-muted-foreground/60 text-xs mt-1">点击上方按钮添加水电表读数 🔌💧</p>
            </div>
          ) : (
            <div className="space-y-3">
              {readings.map((reading, idx) => (
                <div
                  key={reading.id}
                  className="border border-border/50 rounded-lg overflow-hidden animate-fade-in-up cursor-pointer hover:shadow-sm transition-shadow"
                  style={{ animationDelay: `${idx * 60}ms` }}
                  onClick={() => setDetailReading(reading)}
                >
                  {/* Date header */}
                  <div className="flex items-center justify-between px-3.5 py-2 bg-muted/30 border-b border-border/30">
                    <div className="flex items-center gap-2">
                      <Calendar className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="text-xs font-medium text-foreground">
                        {formatDate(reading.reading_date)}
                      </span>
                      {reading.notes && (
                        <span className="text-[10px] text-muted-foreground truncate max-w-[120px]">
                          — {reading.notes}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-0.5">
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 hover:bg-primary/10 hover:text-primary"
                        onClick={(e) => { e.stopPropagation(); handleStartEdit(reading); }}
                      >
                        <Pencil className="h-3 w-3" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 hover:bg-destructive/10 hover:text-destructive"
                        onClick={(e) => { e.stopPropagation(); handleDelete(reading.id); }}
                      >
                        <Trash2 className="h-3 w-3" />
                      </Button>
                    </div>
                  </div>

                  {/* Readings row */}
                  <div className="grid grid-cols-3 divide-x divide-border/20">
                    <div className="flex items-center gap-2 px-3.5 py-2.5">
                      <Zap className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                      <div>
                        <p className="text-[10px] text-muted-foreground">电</p>
                        <p className="text-sm font-semibold text-foreground">
                          {reading.electricity_reading} <span className="text-[10px] font-normal text-muted-foreground">度</span>
                          {(() => {
                            const d = deltaMap.get(reading.id);
                            if (!d) return null;
                            const v = d.elec;
                            const sign = v > 0 ? "+" : "";
                            const color = v > 0 ? "text-emerald-500" : v < 0 ? "text-red-400" : "text-muted-foreground";
                            return (
                              <span className={`text-[10px] font-medium ml-1 ${color}`}>
                                {sign}{v}
                              </span>
                            );
                          })()}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 px-3.5 py-2.5">
                      <Droplets className="h-3.5 w-3.5 text-blue-500 shrink-0" />
                      <div>
                        <p className="text-[10px] text-muted-foreground">凉水</p>
                        <p className="text-sm font-semibold text-foreground">
                          {reading.cold_water_reading} <span className="text-[10px] font-normal text-muted-foreground">吨</span>
                          {(() => {
                            const d = deltaMap.get(reading.id);
                            if (!d) return null;
                            const v = d.cold;
                            const sign = v > 0 ? "+" : "";
                            const color = v > 0 ? "text-emerald-500" : v < 0 ? "text-red-400" : "text-muted-foreground";
                            return (
                              <span className={`text-[10px] font-medium ml-1 ${color}`}>
                                {sign}{v}
                              </span>
                            );
                          })()}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 px-3.5 py-2.5">
                      <Thermometer className="h-3.5 w-3.5 text-red-500 shrink-0" />
                      <div>
                        <p className="text-[10px] text-muted-foreground">热水</p>
                        <p className="text-sm font-semibold text-foreground">
                          {reading.hot_water_reading} <span className="text-[10px] font-normal text-muted-foreground">吨</span>
                          {(() => {
                            const d = deltaMap.get(reading.id);
                            if (!d) return null;
                            const v = d.hot;
                            const sign = v > 0 ? "+" : "";
                            const color = v > 0 ? "text-emerald-500" : v < 0 ? "text-red-400" : "text-muted-foreground";
                            return (
                              <span className={`text-[10px] font-medium ml-1 ${color}`}>
                                {sign}{v}
                              </span>
                            );
                          })()}
                        </p>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Dialog */}
      <MeterReadingDialog
        open={dialogOpen}
        onClose={() => { setDialogOpen(false); setEditData(null); }}
        onCreated={handleCreated}
        onUpdated={handleUpdated}
        editData={editData}
      />

      <ConfirmDialog
        open={confirmDeleteId !== null}
        onClose={() => setConfirmDeleteId(null)}
        onConfirm={handleConfirmDelete}
        variant="danger"
        title="删除抄表记录"
        message="确定删除这条抄表记录吗？删除后会影响月度统计。"
      />

      {/* 抄表记录详情预览 */}
      {detailReading && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div
            className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
            onClick={() => setDetailReading(null)}
          />
          <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up">
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900/30">
                  <Home className="h-4 w-4 text-amber-500" />
                </div>
                <h2 className="text-base font-semibold text-foreground">抄表详情</h2>
              </div>
              <button
                onClick={() => setDetailReading(null)}
                className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                <Calendar className="h-3.5 w-3.5" />
                <span className="text-foreground font-medium">{formatDate(detailReading.reading_date)}</span>
              </div>
              <div className="space-y-3">
                <div className="flex items-center justify-between p-3 rounded-lg bg-amber-50 dark:bg-amber-900/20 border border-amber-100 dark:border-amber-900/30">
                  <div className="flex items-center gap-2">
                    <Zap className="h-4 w-4 text-amber-500" />
                    <span className="text-sm">电</span>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-semibold text-foreground">{detailReading.electricity_reading} <span className="text-xs font-normal text-muted-foreground">度</span></p>
                    {(() => {
                      const d = deltaMap.get(detailReading.id);
                      if (!d) return null;
                      const v = d.elec;
                      const sign = v > 0 ? "+" : "";
                      return (
                        <p className={`text-xs font-medium ${v > 0 ? "text-emerald-500" : v < 0 ? "text-red-400" : "text-muted-foreground"}`}>
                          增量: {sign}{v} 度
                        </p>
                      );
                    })()}
                  </div>
                </div>
                <div className="flex items-center justify-between p-3 rounded-lg bg-blue-50 dark:bg-blue-900/20 border border-blue-100 dark:border-blue-900/30">
                  <div className="flex items-center gap-2">
                    <Droplets className="h-4 w-4 text-blue-500" />
                    <span className="text-sm">凉水</span>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-semibold text-foreground">{detailReading.cold_water_reading} <span className="text-xs font-normal text-muted-foreground">吨</span></p>
                    {(() => {
                      const d = deltaMap.get(detailReading.id);
                      if (!d) return null;
                      const v = d.cold;
                      const sign = v > 0 ? "+" : "";
                      return (
                        <p className={`text-xs font-medium ${v > 0 ? "text-emerald-500" : v < 0 ? "text-red-400" : "text-muted-foreground"}`}>
                          增量: {sign}{v} 吨
                        </p>
                      );
                    })()}
                  </div>
                </div>
                <div className="flex items-center justify-between p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-100 dark:border-red-900/30">
                  <div className="flex items-center gap-2">
                    <Thermometer className="h-4 w-4 text-red-500" />
                    <span className="text-sm">热水</span>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-semibold text-foreground">{detailReading.hot_water_reading} <span className="text-xs font-normal text-muted-foreground">吨</span></p>
                    {(() => {
                      const d = deltaMap.get(detailReading.id);
                      if (!d) return null;
                      const v = d.hot;
                      const sign = v > 0 ? "+" : "";
                      return (
                        <p className={`text-xs font-medium ${v > 0 ? "text-emerald-500" : v < 0 ? "text-red-400" : "text-muted-foreground"}`}>
                          增量: {sign}{v} 吨
                        </p>
                      );
                    })()}
                  </div>
                </div>
              </div>
              {detailReading.notes && (
                <div className="pt-3 border-t border-border/30">
                  <p className="text-xs text-muted-foreground/50 mb-1">备注</p>
                  <p className="text-sm text-muted-foreground leading-relaxed whitespace-pre-wrap">
                    {detailReading.notes}
                  </p>
                </div>
              )}

              {/* 共享信息 */}
              <ShareInfoSection
                scope={detailReading.scope}
                sharedWith={detailReading.shared_with}
                createdBy={detailReading.created_by}
                createdAt={detailReading.created_at}
                updatedAt={detailReading.updated_at || undefined}
              />
            </div>
            <div className="flex justify-end px-5 py-3 border-t border-border">
              <Button variant="ghost" onClick={() => setDetailReading(null)}>关闭</Button>
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
