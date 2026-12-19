import {
  BookOpen,
  Calendar,
  ClipboardList,
  Gift,
  Home,
  ListTodo,
  // Package, // 快递功能已停用
  ShoppingCart,
  Sparkles,
  Utensils,
  type LucideIcon,
} from "lucide-react";

export type WorkModuleKey =
  | "events"
  | "todos"
  // | "packages" // 快递功能已停用
  | "anniversaries"
  | "worklogs"
  | "rentals"
  | "tasks"
  | "shopping"
  | "wishes"
  | "menu";

export interface WorkModuleDefinition {
  key: WorkModuleKey;
  label: string;
  description: string;
  icon: LucideIcon;
  color: string;
  bg: string;
}

/** 工作台模块定义（默认顺序） */
export const WORK_MODULES: WorkModuleDefinition[] = [
  {
    key: "events",
    label: "日程管理",
    description: "查看和管理日程安排、会议提醒",
    icon: Calendar,
    color: "text-violet-600 dark:text-violet-400",
    bg: "bg-violet-100 dark:bg-violet-900/40",
  },
  {
    key: "todos",
    label: "待办事项",
    description: "跟踪任务进度，管理待办清单",
    icon: ListTodo,
    color: "text-purple-600 dark:text-purple-400",
    bg: "bg-purple-100 dark:bg-purple-900/40",
  },
  // { // 快递功能已停用（保留组件与接口以便日后恢复）
  //   key: "packages",
  //   label: "快递追踪",
  //   description: "追踪包裹状态，自动识别快递公司",
  //   icon: Package,
  //   color: "text-indigo-600 dark:text-indigo-400",
  //   bg: "bg-indigo-100 dark:bg-indigo-900/40",
  // },
  {
    key: "anniversaries",
    label: "纪念日",
    description: "记录重要日子，倒数计时提醒",
    icon: Gift,
    color: "text-rose-600 dark:text-rose-400",
    bg: "bg-rose-100 dark:bg-rose-900/40",
  },
  {
    key: "worklogs",
    label: "工作日志",
    description: "记录工作内容，生成周/月汇报",
    icon: BookOpen,
    color: "text-emerald-600 dark:text-emerald-400",
    bg: "bg-emerald-100 dark:bg-emerald-900/40",
  },
  {
    key: "rentals",
    label: "租房水电",
    description: "记录水电读数，计算月度费用",
    icon: Home,
    color: "text-amber-600 dark:text-amber-400",
    bg: "bg-amber-100 dark:bg-amber-900/40",
  },
  {
    key: "tasks",
    label: "工作任务",
    description: "管理任务优先级、进度和时间线",
    icon: ClipboardList,
    color: "text-blue-600 dark:text-blue-400",
    bg: "bg-blue-100 dark:bg-blue-900/40",
  },
  {
    key: "shopping",
    label: "购物清单",
    description: "网购和线下购物清单，支持共享",
    icon: ShoppingCart,
    color: "text-emerald-600 dark:text-emerald-400",
    bg: "bg-emerald-100 dark:bg-emerald-900/40",
  },
  {
    key: "wishes",
    label: "愿望清单",
    description: "记录想要的礼物和心愿，默认不共享，也可指定共享给 TA",
    icon: Sparkles,
    color: "text-pink-600 dark:text-pink-400",
    bg: "bg-pink-100 dark:bg-pink-900/40",
  },
  {
    key: "menu",
    label: "家庭小馆",
    description: "像点外卖一样点菜，商家管理菜品和菜单",
    icon: Utensils,
    color: "text-orange-600 dark:text-orange-400",
    bg: "bg-orange-100 dark:bg-orange-900/40",
  },
];

export const MODULE_BY_KEY: Record<WorkModuleKey, WorkModuleDefinition> =
  WORK_MODULES.reduce(
    (acc, module) => {
      acc[module.key] = module;
      return acc;
    },
    {} as Record<WorkModuleKey, WorkModuleDefinition>
  );

/** 用户保存的模块顺序与显隐状态 */
export interface ModulePreference {
  key: WorkModuleKey;
  visible: boolean;
}

const STORAGE_PREFIX = "tulip_work_modules";

function storageKey(accountId: number | string): string {
  return `${STORAGE_PREFIX}_${accountId}`;
}

export function getDefaultModulePreferences(): ModulePreference[] {
  return WORK_MODULES.map(({ key }) => ({ key, visible: true }));
}

/** 校验并补全模块偏好：丢弃非法/重复项，保留原顺序，新上线模块自动追加为显示 */
export function normalizeModulePreferences(parsed: unknown): ModulePreference[] {
  if (!Array.isArray(parsed)) return getDefaultModulePreferences();

  const seen = new Set<WorkModuleKey>();
  const result: ModulePreference[] = [];
  for (const item of parsed) {
    const key = (item as { key?: unknown })?.key;
    if (
      typeof key !== "string" ||
      !Object.prototype.hasOwnProperty.call(MODULE_BY_KEY, key)
    ) {
      continue;
    }
    const moduleKey = key as WorkModuleKey;
    if (seen.has(moduleKey)) continue;
    seen.add(moduleKey);
    result.push({
      key: moduleKey,
      visible: (item as { visible?: unknown }).visible !== false,
    });
  }

  // 兼容后续新增的模块：未保存过的模块追加到末尾并默认显示
  for (const { key } of WORK_MODULES) {
    if (!seen.has(key)) result.push({ key, visible: true });
  }
  return result;
}

/** 读取指定账号的本地缓存偏好；服务端渲染、无缓存或数据损坏时返回 null */
export function loadCachedModulePreferences(
  accountId: number | string
): ModulePreference[] | null {
  if (typeof window === "undefined") return null;

  try {
    const raw = localStorage.getItem(storageKey(accountId));
    if (!raw) return null;
    return normalizeModulePreferences(JSON.parse(raw));
  } catch {
    return null;
  }
}

/** 写入指定账号的本地缓存偏好（仅作缓存/迁移源，数据库才是权威来源） */
export function saveCachedModulePreferences(
  accountId: number | string,
  preferences: ModulePreference[]
): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(storageKey(accountId), JSON.stringify(preferences));
  } catch {
    // localStorage 不可用（隐私模式/容量已满）时静默失败，不影响页面使用
  }
}

/** 清除指定账号的本地缓存（账号被删除后调用，避免被复用 ID 的新账号迁移继承） */
export function clearCachedModulePreferences(accountId: number | string): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.removeItem(storageKey(accountId));
  } catch {
    // localStorage 不可用时忽略
  }
}
