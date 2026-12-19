/**
 * 应用内自更新（Android APK）
 *
 * 原生侧由 AppUpdaterPlugin（frontend/android/.../AppUpdaterPlugin.java）提供：
 * - getInfo() → { versionCode, versionName, packageName, platform, canInstall }
 * - downloadAndInstall({ url, sha256 }) → { status: "installing" | "permission_required" }
 * - openInstallPermissionSettings()
 * - 事件 downloadProgress → { percent, downloaded, total }
 *
 * 普通浏览器 / 非 Android 原生环境所有函数返回 null 或空操作。
 */
import { API_BASE } from "./api-base";
import { checkAppUpdate, type AppUpdateInfo } from "./api";

export interface NativeAppInfo {
  versionCode: number;
  versionName: string;
  packageName: string;
  platform: string;
  canInstall: boolean;
}

export interface DownloadProgress {
  percent: number;
  downloaded: number;
  total: number;
}

export interface AppUpdateCheckResult {
  current: NativeAppInfo;
  info: AppUpdateInfo;
}

export interface InstallResult {
  status: "installing" | "permission_required";
}

interface AppUpdaterPlugin {
  getInfo(): Promise<NativeAppInfo>;
  downloadAndInstall(options: {
    url: string;
    sha256?: string | null;
  }): Promise<InstallResult>;
  openInstallPermissionSettings(): Promise<void>;
  addListener(
    eventName: "downloadProgress",
    listener: (data: DownloadProgress) => void
  ): Promise<{ remove: () => Promise<void> }>;
}

interface AndroidPluginContext {
  plugin: AppUpdaterPlugin;
}

/** 动态加载 @capacitor/core，避免 SSR / 普通浏览器构建时触碰原生对象 */
async function getAndroidPlugin(): Promise<AndroidPluginContext | null> {
  if (typeof window === "undefined") return null;
  try {
    const mod = await import("@capacitor/core");
    if (
      !mod.Capacitor.isNativePlatform() ||
      mod.Capacitor.getPlatform() !== "android"
    ) {
      return null;
    }
    const plugin = mod.registerPlugin<AppUpdaterPlugin>("AppUpdater");
    return { plugin };
  } catch {
    return null;
  }
}

/** 当前是否运行在 Android 原生壳中（网页 / 其他平台返回 false） */
export async function isNativeAndroid(): Promise<boolean> {
  const ctx = await getAndroidPlugin();
  return ctx !== null;
}

/** 读取原生壳版本信息；旧版安装包没有更新插件时返回 null */
export async function getNativeAppInfo(): Promise<NativeAppInfo | null> {
  const ctx = await getAndroidPlugin();
  if (!ctx) return null;
  try {
    return await ctx.plugin.getInfo();
  } catch {
    // 旧版 APK 尚未包含 AppUpdater 插件
    return null;
  }
}

/** 检查更新：返回当前版本与服务端提供的最新版本信息 */
export async function checkForAppUpdate(): Promise<AppUpdateCheckResult | null> {
  const current = await getNativeAppInfo();
  if (!current) return null;
  const info = await checkAppUpdate(current.versionCode, "android");
  return { current, info };
}

/** 下载并调起系统安装器；进度通过 onProgress 回调 */
export async function downloadAndInstallAppUpdate(
  info: AppUpdateInfo,
  onProgress?: (progress: DownloadProgress) => void
): Promise<InstallResult | null> {
  const ctx = await getAndroidPlugin();
  if (!ctx) return null;
  if (!info.apk_url) {
    throw new Error("服务端未提供安装包地址");
  }
  const url = /^https?:\/\//.test(info.apk_url)
    ? info.apk_url
    : `${API_BASE}${info.apk_url}`;

  let listener: { remove: () => Promise<void> } | null = null;
  if (onProgress) {
    try {
      listener = await ctx.plugin.addListener("downloadProgress", onProgress);
    } catch {
      // 监听进度失败不影响下载
    }
  }
  try {
    return await ctx.plugin.downloadAndInstall({
      url,
      sha256: info.sha256,
    });
  } finally {
    if (listener) {
      try {
        await listener.remove();
      } catch {
        // 忽略取消监听失败
      }
    }
  }
}

/** 打开系统「允许安装未知应用」设置页 */
export async function openInstallPermissionSettings(): Promise<void> {
  const ctx = await getAndroidPlugin();
  if (!ctx) return;
  try {
    await ctx.plugin.openInstallPermissionSettings();
  } catch {
    // 忽略
  }
}
