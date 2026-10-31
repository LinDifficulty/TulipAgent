import type { DishData, GroupMember } from "@/lib/api";
import { formatMonthDay, todayInShanghai } from "@/lib/date-utils";

export interface MenuCartItem {
  dish: DishData;
  quantity: number;
}

export const DISH_CATEGORIES = [
  { value: "meat", label: "荤菜", emoji: "🍖" },
  { value: "veg", label: "素菜", emoji: "🥬" },
  { value: "soup", label: "汤羹", emoji: "🍲" },
  { value: "cold", label: "凉菜", emoji: "🥗" },
  { value: "staple", label: "主食", emoji: "🍚" },
  { value: "dessert", label: "甜点", emoji: "🍰" },
  { value: "drink", label: "饮品", emoji: "🥤" },
  { value: "other", label: "其他", emoji: "🍽️" },
] as const;

export const CATEGORY_LABELS: Record<string, string> = Object.fromEntries(
  DISH_CATEGORIES.map((category) => [category.value, category.label])
);

export const CATEGORY_STYLES: Record<string, string> = {
  meat: "bg-rose-100 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-900/40",
  veg: "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900/40",
  soup: "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-900/40",
  cold: "bg-cyan-100 text-cyan-700 border-cyan-200 dark:bg-cyan-950/40 dark:text-cyan-300 dark:border-cyan-900/40",
  staple: "bg-orange-100 text-orange-700 border-orange-200 dark:bg-orange-950/40 dark:text-orange-300 dark:border-orange-900/40",
  dessert:
    "bg-pink-100 text-pink-700 border-pink-200 dark:bg-pink-950/40 dark:text-pink-300 dark:border-pink-900/40",
  drink:
    "bg-blue-100 text-blue-700 border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-900/40",
  other:
    "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800/50 dark:text-slate-300 dark:border-slate-700",
};

/** 上海时区的默认菜单标题，如“10月31日 点菜” */
export function defaultOrderTitle(): string {
  return `${formatMonthDay(todayInShanghai())} 点菜`;
}

/** 把后端返回的 UTC 时间解析为 Date */
export function parseServerTime(value: string): Date {
  if (/[zZ]$|[+-]\d{2}:?\d{2}$/.test(value)) return new Date(value);
  return new Date(`${value}Z`);
}

export function formatOrderTime(value: string): string {
  const date = parseServerTime(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function memberName(
  id: string,
  members: GroupMember[],
  account?: { id: number; nickname: string } | null
): string {
  if (account && String(account.id) === String(id)) return account.nickname;
  const member = members.find((item) => String(item.id) === String(id));
  return member?.nickname || `用户${id}`;
}
