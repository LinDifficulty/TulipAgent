/**
 * 离线快照本地缓存（Web 离线只读查看用）
 *
 * 快照接口 GET /api/offline/snapshot 返回当前账号可见的只读摘要；
 * 有网时由 OfflineGate 定时刷新并写入 localStorage + 原生壳，
 * 断网后 OfflineGate 读取这里的数据展示离线只读面板。
 */
import type { OfflineSnapshot } from "./api";

const SNAPSHOT_KEY = "tulip_offline_snapshot_v1";

/** 打开离线快照面板时派发的窗口事件 */
export const OPEN_OFFLINE_SNAPSHOT_EVENT = "tulip:open-offline-snapshot";
/** 离线快照更新时派发的窗口事件 */
export const OFFLINE_SNAPSHOT_UPDATED_EVENT = "tulip:offline-snapshot-updated";

export interface CachedOfflineSnapshot {
  snapshot: OfflineSnapshot;
  savedAt: number;
  accountId?: number | null;
}

export function saveOfflineSnapshotCache(
  snapshot: OfflineSnapshot,
  accountId?: number | null
): CachedOfflineSnapshot {
  const entry: CachedOfflineSnapshot = {
    snapshot,
    savedAt: Date.now(),
    accountId: accountId ?? null,
  };
  if (typeof window !== "undefined") {
    try {
      localStorage.setItem(SNAPSHOT_KEY, JSON.stringify(entry));
    } catch {
      // localStorage 不可用或容量不足时忽略
    }
  }
  return entry;
}

export function loadOfflineSnapshotCache(): CachedOfflineSnapshot | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(SNAPSHOT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedOfflineSnapshot;
    if (!parsed || typeof parsed !== "object" || !parsed.snapshot) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function clearOfflineSnapshotCache(): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.removeItem(SNAPSHOT_KEY);
  } catch {
    // 忽略
  }
}
