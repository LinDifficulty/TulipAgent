/**
 * 家庭小馆使用的日期工具。
 *
 * 业务日期统一按上海时区计算；日期字符串统一为 "YYYY-MM-DD"。
 */

const SHANGHAI_TZ = "Asia/Shanghai";

/** 上海时区的今天 */
export function todayInShanghai(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: SHANGHAI_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const get = (type: string) =>
    parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

/** 例：10月28日 */
export function formatMonthDay(dateStr: string): string {
  const [, month, day] = dateStr.split("-").map(Number);
  return `${month}月${day}日`;
}
