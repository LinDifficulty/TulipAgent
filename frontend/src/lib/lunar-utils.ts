/**
 * 农历/公历纪念日倒计时工具。
 *
 * 约定：后端存储的 date 永远是公历日期；农历纪念日存的是用户所选农历日期在
 * 锚定年份对应的公历日期，农历月日由该日期反推（闰月为负数，如 -6 表示闰六月）。
 *
 * 倒计时规则与后端 backend/app/utils/lunar.py 保持一致：
 * - 每年重复：取下一个同名农历月日；闰月纪念日在没有闰月的年份按同名平月计算。
 * - 每月重复：依次经过每个农历月（含闰月）；日号超出当月天数时取当月最后一天。
 * - 不重复：只按存储的公历日期计算，已过则返回负数天数。
 */
import { Lunar, LunarMonth, Solar } from "lunar-javascript";

const MS_PER_DAY = 24 * 60 * 60 * 1000;

/** 农历月名映射（索引 0 占位） */
const LUNAR_MONTH_NAMES = [
  "",
  "正月", "二月", "三月", "四月", "五月", "六月",
  "七月", "八月", "九月", "十月", "冬月", "腊月",
];

/** 农历日名映射（索引 0 占位） */
const LUNAR_DAY_NAMES = [
  "",
  "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
  "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
  "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
];

export interface AnniversaryCountdown {
  /** 距下次发生还有多少天；0 = 今天；仅「不重复」的已过日期为负数 */
  days: number;
  /** 展示文案：就是今天！/ 还有 N 天 / 已过 N 天 */
  label: string;
  /** 下次发生（或原始发生）的公历日期 YYYY-MM-DD */
  nextDate: string;
  /** 农历纪念日下次发生日期对应的农历文案，如 八月十五 / 闰六月初一 */
  lunarLabel?: string;
  /** 闰月纪念日遇到没有闰月的年份，按同名平月计算 */
  leapFallback?: boolean;
}

interface LunarInfo {
  year: number;
  /** 负数表示闰月 */
  month: number;
  day: number;
  label: string;
}

interface LunarOccurrence {
  solarDate: Date;
  month: number;
  day: number;
  leapFallback: boolean;
}

// ─── 日期基础工具（全部按本地日期处理，避免 UTC 解析导致跨天） ─────────────

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function toDateString(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function parseDateOnly(value: string): Date {
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(value.trim());
  if (match) {
    return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  }
  const fallback = new Date(value);
  if (Number.isNaN(fallback.getTime())) {
    throw new Error(`无效日期：${value}`);
  }
  return new Date(fallback.getFullYear(), fallback.getMonth(), fallback.getDate());
}

function startOfToday(): Date {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

/** 按日历天数计算差值（不受时区/夏令时影响） */
function diffInDays(target: Date, from: Date): number {
  const targetUtc = Date.UTC(target.getFullYear(), target.getMonth(), target.getDate());
  const fromUtc = Date.UTC(from.getFullYear(), from.getMonth(), from.getDate());
  return Math.round((targetUtc - fromUtc) / MS_PER_DAY);
}

function daysLabel(days: number): string {
  if (days === 0) return "就是今天！";
  if (days > 0) return `还有 ${days} 天`;
  return `已过 ${-days} 天`;
}

function daysInSolarMonth(year: number, monthIndex: number): number {
  return new Date(year, monthIndex + 1, 0).getDate();
}

// ─── 农历基础工具 ───────────────────────────────────────────────────────────

function getLunarMonthInfo(year: number, month: number): LunarMonth | null {
  try {
    return LunarMonth.fromYm(year, month);
  } catch {
    return null;
  }
}

function formatLunarMonthDay(month: number, day: number): string {
  const prefix = month < 0 ? "闰" : "";
  const absMonth = Math.abs(month);
  const monthName = LUNAR_MONTH_NAMES[absMonth] || `${absMonth}月`;
  const dayName = LUNAR_DAY_NAMES[day] || `${day}日`;
  return `${prefix}${monthName}${dayName}`;
}

function getLunarInfo(date: Date): LunarInfo {
  const solar = Solar.fromYmd(date.getFullYear(), date.getMonth() + 1, date.getDate());
  const lunar = solar.getLunar();
  const month = lunar.getMonth();
  return {
    year: lunar.getYear(),
    month,
    day: lunar.getDay(),
    label: formatLunarMonthDay(month, lunar.getDay()),
  };
}

/**
 * 把农历月日解析成指定农历年份中的公历日期。
 * 闰月在该年不存在时回退到同名平月；日号超过当月天数时取月末。
 */
function resolveLunarOccurrence(
  lunarYear: number,
  storedMonth: number,
  storedDay: number
): LunarOccurrence {
  let month = storedMonth;
  let leapFallback = false;

  if (month < 0 && !getLunarMonthInfo(lunarYear, month)) {
    month = -month;
    leapFallback = true;
  }

  const info = getLunarMonthInfo(lunarYear, month);
  if (!info) {
    throw new Error(`无效的农历月份：${lunarYear}-${month}`);
  }

  const day = Math.min(storedDay, info.getDayCount());
  const solar = Lunar.fromYmd(lunarYear, month, day).getSolar();
  return {
    solarDate: new Date(solar.getYear(), solar.getMonth() - 1, solar.getDay()),
    month,
    day,
    leapFallback,
  };
}

/** 下一个农历月（包含闰月）。month 为负数表示闰月。 */
function nextLunarMonth(year: number, month: number): { year: number; month: number } {
  if (month < 0) {
    const regular = -month;
    return regular === 12 ? { year: year + 1, month: 1 } : { year, month: regular + 1 };
  }
  if (getLunarMonthInfo(year, -month)) {
    return { year, month: -month };
  }
  return month === 12 ? { year: year + 1, month: 1 } : { year, month: month + 1 };
}

// ─── 倒计时计算 ─────────────────────────────────────────────────────────────

function solarCountdown(
  storedDate: Date,
  today: Date,
  repeatRule: string
): AnniversaryCountdown {
  const month = storedDate.getMonth();
  const day = storedDate.getDate();

  let target: Date;
  if (repeatRule === "monthly") {
    const monthDay = (year: number, monthIndex: number) =>
      new Date(year, monthIndex, Math.min(day, daysInSolarMonth(year, monthIndex)));

    target = monthDay(today.getFullYear(), today.getMonth());
    if (target < today) {
      const nextMonth = new Date(today.getFullYear(), today.getMonth() + 1, 1);
      target = monthDay(nextMonth.getFullYear(), nextMonth.getMonth());
    }
  } else {
    // 每年：2 月 29 日在平年自动落到 2 月 28 日
    const yearlyDate = (year: number) =>
      new Date(year, month, Math.min(day, daysInSolarMonth(year, month)));

    target = yearlyDate(today.getFullYear());
    if (target < today) {
      target = yearlyDate(today.getFullYear() + 1);
    }
  }

  const days = diffInDays(target, today);
  return { days, label: daysLabel(days), nextDate: toDateString(target) };
}

function lunarCountdown(
  storedDate: Date,
  today: Date,
  repeatRule: string
): AnniversaryCountdown {
  const storedLunar = getLunarInfo(storedDate);
  const todayLunar = getLunarInfo(today);

  let occurrence: LunarOccurrence;
  if (repeatRule === "monthly") {
    occurrence = resolveLunarOccurrence(
      todayLunar.year,
      todayLunar.month,
      storedLunar.day
    );
    if (occurrence.solarDate < today) {
      const next = nextLunarMonth(todayLunar.year, todayLunar.month);
      occurrence = resolveLunarOccurrence(next.year, next.month, storedLunar.day);
    }
  } else {
    occurrence = resolveLunarOccurrence(
      todayLunar.year,
      storedLunar.month,
      storedLunar.day
    );
    if (occurrence.solarDate < today) {
      occurrence = resolveLunarOccurrence(
        todayLunar.year + 1,
        storedLunar.month,
        storedLunar.day
      );
    }
  }

  const days = diffInDays(occurrence.solarDate, today);
  return {
    days,
    label: daysLabel(days),
    nextDate: toDateString(occurrence.solarDate),
    lunarLabel: formatLunarMonthDay(occurrence.month, occurrence.day),
    leapFallback: occurrence.leapFallback,
  };
}

/**
 * 根据纪念日数据计算距离下次还有多少天。
 *
 * @param dateStr 存储的公历日期 YYYY-MM-DD
 * @param calendarType "solar" | "lunar"
 * @param repeatRule "yearly" | "monthly" | "none"
 * @param from 参照日期（默认今天，便于测试注入）
 */
export function daysUntilAnniversary(
  dateStr: string,
  calendarType: string = "solar",
  repeatRule: string = "yearly",
  from: Date = startOfToday()
): AnniversaryCountdown {
  const today = new Date(from.getFullYear(), from.getMonth(), from.getDate());

  try {
    const storedDate = parseDateOnly(dateStr);

    if (repeatRule === "none") {
      const days = diffInDays(storedDate, today);
      const lunar = calendarType === "lunar" ? getLunarInfo(storedDate) : null;
      return {
        days,
        label: daysLabel(days),
        nextDate: toDateString(storedDate),
        lunarLabel: lunar?.label,
      };
    }

    if (calendarType === "lunar") {
      return lunarCountdown(storedDate, today, repeatRule);
    }
    return solarCountdown(storedDate, today, repeatRule);
  } catch (error) {
    console.error("计算纪念日倒计时失败:", dateStr, error);
    return {
      days: Number.MAX_SAFE_INTEGER,
      label: "日期无效",
      nextDate: dateStr,
    };
  }
}

/**
 * 将公历日期字符串转为农历显示字符串。
 * @param dateStr 公历日期 YYYY-MM-DD
 * @returns 如 "正月初一" / "闰六月初一"
 */
export function toLunarDateString(dateStr: string): string {
  try {
    return getLunarInfo(parseDateOnly(dateStr)).label;
  } catch (error) {
    console.error("转换农历日期失败:", dateStr, error);
    return dateStr;
  }
}

/**
 * 获取重复规则的显示标签
 */
export function getRepeatLabel(repeatRule: string): string {
  switch (repeatRule) {
    case "yearly":
      return "每年";
    case "monthly":
      return "每月";
    case "none":
      return "不重复";
    default:
      return repeatRule;
  }
}

/**
 * 获取日历类型的显示标签
 */
export function getCalendarTypeLabel(calendarType: string): string {
  return calendarType === "lunar" ? "农历" : "公历";
}
