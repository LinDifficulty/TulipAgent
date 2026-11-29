/**
 * 农历/公历纪念日工具函数
 */
import { Lunar, Solar } from "lunar-javascript";

/**
 * 安全创建农历日期，如果当月没有该日期（如农历四月只有29天但选了30），
 * 则回退到该月最后一天
 */
function safeLunarFromYmd(year: number, month: number, day: number): Lunar {
  try {
    return Lunar.fromYmd(year, month, day);
  } catch {
    // 当月天数不足，尝试逐天回退
    for (let d = day - 1; d >= 1; d--) {
      try {
        return Lunar.fromYmd(year, month, d);
      } catch {
        continue;
      }
    }
    // 极端情况：回退到上个月
    const prevMonth = month === 1 ? 12 : month - 1;
    const prevYear = month === 1 ? year - 1 : year;
    for (let d = 30; d >= 1; d--) {
      try {
        return Lunar.fromYmd(prevYear, prevMonth, d);
      } catch {
        continue;
      }
    }
    throw new Error(`无法为 ${year}-${month}-${day} 找到有效的农历日期`);
  }
}

/**
 * 获取农历月份的天数
 */
function getLunarMonthDays(year: number, month: number): number {
  for (let d = 30; d >= 29; d--) {
    try {
      Lunar.fromYmd(year, month, d);
      return d;
    } catch {
      continue;
    }
  }
  return 29;
}

/**
 * 根据纪念日数据计算距离下次还有多少天
 *
 * @param dateStr 存储的公历日期 YYYY-MM-DD
 * @param calendarType "solar" | "lunar"
 * @param repeatRule "yearly" | "monthly" | "none"
 * @returns { days: number, label: string }
 */
export function daysUntilAnniversary(
  dateStr: string,
  calendarType: string = "solar",
  repeatRule: string = "yearly"
): { days: number; label: string } {
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const storedDate = new Date(dateStr);

  if (repeatRule === "none") {
    // 不重复：直接计算与存储日期（或今年对应日期）的差值
    // 对于不重复的，只算一次，用原始日期
    const diff = Math.ceil(
      (storedDate.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
    );
    if (diff === 0) return { days: 0, label: "就是今天！" };
    if (diff > 0) return { days: diff, label: `还有 ${diff} 天` };
    return { days: -diff, label: `已过 ${-diff} 天` };
  }

  if (calendarType === "lunar") {
    return calcLunarDays(storedDate, today, repeatRule);
  }

  // 公历
  return calcSolarDays(storedDate, today, repeatRule);
}

/**
 * 公历纪念日计算
 */
/**
 * 把日号夹到目标月份的最后一天，避免 31 号在 30 天月份溢出到下个月。
 */
function clampDay(year: number, month: number, day: number): number {
  const lastDay = new Date(year, month + 1, 0).getDate();
  return Math.min(day, lastDay);
}

function calcSolarDays(
  storedDate: Date,
  today: Date,
  repeatRule: string
): { days: number; label: string } {
  const d = storedDate;

  if (repeatRule === "monthly") {
    // 每月重复：取日号（夹到月末），放在本月或下月
    let target = new Date(
      today.getFullYear(),
      today.getMonth(),
      clampDay(today.getFullYear(), today.getMonth(), d.getDate())
    );
    if (target < today) {
      const nextMonth = new Date(today.getFullYear(), today.getMonth() + 1, 1);
      target = new Date(
        nextMonth.getFullYear(),
        nextMonth.getMonth(),
        clampDay(nextMonth.getFullYear(), nextMonth.getMonth(), d.getDate())
      );
    }
    const diff = Math.ceil(
      (target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
    );
    if (diff === 0) return { days: 0, label: "就是今天！" };
    return { days: diff, label: `还有 ${diff} 天` };
  }

  // yearly (每年重复)：2月29日在平年回退到2月28日
  let next = new Date(
    today.getFullYear(),
    d.getMonth(),
    clampDay(today.getFullYear(), d.getMonth(), d.getDate())
  );
  if (next < today) {
    const nextYear = today.getFullYear() + 1;
    next = new Date(
      nextYear,
      d.getMonth(),
      clampDay(nextYear, d.getMonth(), d.getDate())
    );
  }
  const diff = Math.ceil(
    (next.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
  );
  if (diff === 0) return { days: 0, label: "就是今天！" };
  return { days: diff, label: `还有 ${diff} 天` };
}

/**
 * 农历纪念日计算
 */
function calcLunarDays(
  storedDate: Date,
  today: Date,
  repeatRule: string
): { days: number; label: string } {
  // 从存储的公历日期反推农历月日
  const storedSolar = Solar.fromYmd(
    storedDate.getFullYear(),
    storedDate.getMonth() + 1,
    storedDate.getDate()
  );
  const storedLunar = storedSolar.getLunar();
  const lunarMonth = storedLunar.getMonth();
  const lunarDay = storedLunar.getDay();

  if (repeatRule === "monthly") {
    // 农历每月重复
    // 当前农历月日
    const todaySolar = Solar.fromYmd(
      today.getFullYear(),
      today.getMonth() + 1,
      today.getDate()
    );
    const todayLunar = todaySolar.getLunar();
    const currentLunarYear = todayLunar.getYear();
    const currentLunarMonth = todayLunar.getMonth();

    // 尝试本月
    const maxDay = getLunarMonthDays(currentLunarYear, currentLunarMonth);
    const actualDay = Math.min(lunarDay, maxDay);

    let targetLunar: Lunar;
    try {
      targetLunar = Lunar.fromYmd(currentLunarYear, currentLunarMonth, actualDay);
    } catch {
      targetLunar = safeLunarFromYmd(currentLunarYear, currentLunarMonth, actualDay);
    }

    let targetSolar = targetLunar.getSolar();
    let targetDate = new Date(
      targetSolar.getYear(),
      targetSolar.getMonth() - 1,
      targetSolar.getDay()
    );

    if (targetDate < today) {
      // 下个月
      let nextMonth = currentLunarMonth + 1;
      let nextYear = currentLunarYear;
      if (nextMonth > 12) {
        nextMonth = 1;
        nextYear++;
      }
      const nextMaxDay = getLunarMonthDays(nextYear, nextMonth);
      const nextActualDay = Math.min(lunarDay, nextMaxDay);
      try {
        targetLunar = Lunar.fromYmd(nextYear, nextMonth, nextActualDay);
      } catch {
        targetLunar = safeLunarFromYmd(nextYear, nextMonth, nextActualDay);
      }
      targetSolar = targetLunar.getSolar();
      targetDate = new Date(
        targetSolar.getYear(),
        targetSolar.getMonth() - 1,
        targetSolar.getDay()
      );
    }

    const diff = Math.ceil(
      (targetDate.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
    );
    if (diff === 0) return { days: 0, label: "就是今天！" };
    return { days: diff, label: `还有 ${diff} 天` };
  }

  // 农历每年重复
  const todaySolar = Solar.fromYmd(
    today.getFullYear(),
    today.getMonth() + 1,
    today.getDate()
  );
  const todayLunar = todaySolar.getLunar();
  const currentLunarYear = todayLunar.getYear();

  // 今年农历日期对应的公历日期
  const maxDay = getLunarMonthDays(currentLunarYear, lunarMonth);
  const actualDay = Math.min(lunarDay, maxDay);

  let targetLunar: Lunar;
  try {
    targetLunar = Lunar.fromYmd(currentLunarYear, lunarMonth, actualDay);
  } catch {
    targetLunar = safeLunarFromYmd(currentLunarYear, lunarMonth, actualDay);
  }

  let targetSolar = targetLunar.getSolar();
  let targetDate = new Date(
    targetSolar.getYear(),
    targetSolar.getMonth() - 1,
    targetSolar.getDay()
  );

  if (targetDate < today) {
    // 明年
    const nextLunarYear = currentLunarYear + 1;
    const nextMaxDay = getLunarMonthDays(nextLunarYear, lunarMonth);
    const nextActualDay = Math.min(lunarDay, nextMaxDay);
    try {
      targetLunar = Lunar.fromYmd(nextLunarYear, lunarMonth, nextActualDay);
    } catch {
      targetLunar = safeLunarFromYmd(nextLunarYear, lunarMonth, nextActualDay);
    }
    targetSolar = targetLunar.getSolar();
    targetDate = new Date(
      targetSolar.getYear(),
      targetSolar.getMonth() - 1,
      targetSolar.getDay()
    );
  }

  const diff = Math.ceil(
    (targetDate.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
  );
  if (diff === 0) return { days: 0, label: "就是今天！" };
  return { days: diff, label: `还有 ${diff} 天` };
}

/** 农历月名映射 */
const LUNAR_MONTH_NAMES = [
  "",
  "正月", "二月", "三月", "四月", "五月", "六月",
  "七月", "八月", "九月", "十月", "冬月", "腊月",
];

/** 农历日名映射 */
const LUNAR_DAY_NAMES = [
  "",
  "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
  "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
  "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
];

/**
 * 将公历日期字符串转为农历显示字符串
 * @param dateStr 公历日期 YYYY-MM-DD
 * @returns 如 "正月初一"
 */
export function toLunarDateString(dateStr: string): string {
  const d = new Date(dateStr);
  const solar = Solar.fromYmd(
    d.getFullYear(),
    d.getMonth() + 1,
    d.getDate()
  );
  const lunar = solar.getLunar();
  const monthName = LUNAR_MONTH_NAMES[lunar.getMonth()] || `${lunar.getMonth()}月`;
  const dayName = LUNAR_DAY_NAMES[lunar.getDay()] || `${lunar.getDay()}日`;
  return `${monthName}${dayName}`;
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
