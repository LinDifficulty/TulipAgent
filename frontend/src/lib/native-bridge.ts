/**
 * 原生壳桥接（Android Capacitor + HarmonyOS ArkWeb）
 *
 * Android：本地插件 LocalNotify（frontend/android/.../LocalNotifyPlugin.java）
 * - getStatus / requestPermission / showNotification
 * - configureBackground({ apiBase, token }) 保存令牌并启动后台轮询（AlarmManager）
 * - stopBackground / syncNow
 * - saveOfflineSnapshot / getOfflineSnapshot / clearLocalData
 *
 * HarmonyOS：Index.ets 通过 javaScriptProxy 注入 window.TulipNative（同步方法）
 * - saveAuth(apiBase, token) / clearAuth()
 * - showNotification(id, title, body, linkJson)
 * - requestNotificationPermission()
 * - saveOfflineSnapshot(json) / getOfflineSnapshot() → string
 * - startBackgroundSync() / stopBackgroundSync()
 *
 * 普通浏览器中所有函数都是安全的空操作。
 */

export type NativePlatform = "android" | "harmony" | "web";

export interface LocalNotificationPayload {
  id?: number;
  title: string;
  body?: string;
  /** 通知点击后的跳转信息（JSON 字符串或对象） */
  link?: string;
}

interface AndroidLocalNotifyPlugin {
  getStatus(): Promise<{ available: boolean; notificationsEnabled?: boolean }>;
  requestPermission(): Promise<{ granted: boolean }>;
  showNotification(options: {
    id?: number;
    title: string;
    body?: string;
    link?: string;
  }): Promise<void>;
  configureBackground(options: {
    apiBase: string;
    token: string;
  }): Promise<void>;
  stopBackground(): Promise<void>;
  syncNow(): Promise<void>;
  saveOfflineSnapshot(options: { snapshot: string }): Promise<void>;
  getOfflineSnapshot(): Promise<{ snapshot?: string | null; savedAt?: number | null }>;
  clearLocalData(): Promise<void>;
  consumePendingLink(): Promise<{ link?: string | null }>;
  startVoiceCapture(): Promise<{ started: boolean }>;
  stopVoiceCapture(): Promise<{ wavBase64: string }>;
  cancelVoiceCapture(): Promise<void>;
  startVoiceStream(): Promise<{ started: boolean }>;
  pullVoiceChunk(): Promise<{ pcmBase64?: string; active?: boolean; error?: string }>;
  stopVoiceStream(): Promise<{ pcmBase64?: string }>;
}

/**
 * 为什么要把插件代理包一层普通对象：
 * Capacitor 的插件代理会对任意属性访问（包括 Promise 解析时读取的 `then`）
 * 都返回一个“调用原生方法”的函数，若 async 函数直接 `return registerPlugin(...)`，
 * `await` 会把代理当作 thenable 调用原生 `then` 方法并永久挂起。
 * 返回普通对象 `{ plugin }` 可避免 thenable 同化（与 lib/app-updater.ts 的写法一致）。
 */
interface AndroidPluginContext {
  plugin: AndroidLocalNotifyPlugin;
}

interface HarmonyTulipNative {
  saveAuth(apiBase: string, token: string): void;
  clearAuth(): void;
  showNotification(id: number, title: string, body: string, linkJson: string): void;
  requestNotificationPermission(): void;
  saveOfflineSnapshot(json: string): void;
  getOfflineSnapshot(): string;
  startBackgroundSync(): void;
  stopBackgroundSync(): void;
  consumePendingLink(): string;
  /** 电话模式原生流式录音（新版 HAP 提供；全部为同步方法） */
  startVoiceStream?(): string;
  getVoiceStreamStatus?(): string;
  pullVoiceChunk?(): string;
  stopVoiceStream?(): string;
}

function getHarmonyBridge(): HarmonyTulipNative | null {
  if (typeof window === "undefined") return null;
  const native = (window as unknown as { TulipNative?: HarmonyTulipNative }).TulipNative;
  return native && typeof native.showNotification === "function" ? native : null;
}

async function getAndroidPlugin(): Promise<AndroidPluginContext | null> {
  if (typeof window === "undefined") return null;
  try {
    const mod = await import("@capacitor/core");
    if (!mod.Capacitor.isNativePlatform() || mod.Capacitor.getPlatform() !== "android") {
      return null;
    }
    return { plugin: mod.registerPlugin<AndroidLocalNotifyPlugin>("LocalNotify") };
  } catch {
    return null;
  }
}

/** 当前运行环境：android 原生壳 / harmony 原生壳 / 普通浏览器 */
export async function getNativePlatform(): Promise<NativePlatform> {
  if (getHarmonyBridge()) return "harmony";
  if (await getAndroidPlugin()) return "android";
  return "web";
}

/** 是否运行在原生壳中（离线兜底页、本地通知等原生能力可用） */
export async function isNativeShell(): Promise<boolean> {
  return (await getNativePlatform()) !== "web";
}

/** 请求系统通知权限，返回是否已授权 */
export async function requestNativeNotificationPermission(): Promise<boolean> {
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      harmony.requestNotificationPermission();
    } catch {
      // 忽略
    }
    return true;
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return false;
  try {
    const result = await plugin.requestPermission();
    return !!result?.granted;
  } catch {
    return false;
  }
}

/** 弹出一条系统本地通知（普通浏览器中为空操作） */
export async function showLocalNotification(
  payload: LocalNotificationPayload
): Promise<void> {
  const link =
    typeof payload.link === "string"
      ? payload.link
      : payload.link
        ? JSON.stringify(payload.link)
        : "";
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      harmony.showNotification(
        payload.id ?? 0,
        payload.title || "TulipAgent",
        payload.body || "",
        link
      );
    } catch {
      // 忽略
    }
    return;
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return;
  try {
    await plugin.showNotification({
      id: payload.id,
      title: payload.title || "TulipAgent",
      body: payload.body || "",
      link,
    });
  } catch {
    // 忽略（旧版安装包可能没有该插件）
  }
}

/** 把当前登录态同步到原生壳：用于后台轮询通知 / 离线缓存页面 */
export async function syncNativeAuth(apiBase: string, token: string): Promise<void> {
  if (!token) return;
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      harmony.saveAuth(apiBase, token);
    } catch {
      // 忽略
    }
    return;
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return;
  try {
    await plugin.configureBackground({ apiBase, token });
  } catch {
    // 忽略
  }
}

/** 退出登录时清理原生壳保存的令牌与后台任务 */
export async function clearNativeAuth(): Promise<void> {
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      harmony.clearAuth();
    } catch {
      // 忽略
    }
    return;
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return;
  try {
    await plugin.clearLocalData();
  } catch {
    // 忽略
  }
}

/** 立即触发一次原生后台轮询（App 在前台时调用，发现新通知即弹系统通知） */
export async function syncNativeNow(): Promise<void> {
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return;
  try {
    await plugin.syncNow();
  } catch {
    // 忽略
  }
}

/** 把离线快照保存到原生壳（Android 本地兜底页 / HarmonyOS 后台任务共用） */
export async function saveNativeOfflineSnapshot(snapshotJson: string): Promise<void> {
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      harmony.saveOfflineSnapshot(snapshotJson);
    } catch {
      // 忽略
    }
    return;
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return;
  try {
    await plugin.saveOfflineSnapshot({ snapshot: snapshotJson });
  } catch {
    // 忽略
  }
}

/** 读取原生壳保存的离线快照（无则返回 null） */
export async function getNativeOfflineSnapshot(): Promise<string | null> {
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      const value = harmony.getOfflineSnapshot();
      return value || null;
    } catch {
      return null;
    }
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return null;
  try {
    const result = await plugin.getOfflineSnapshot();
    return result?.snapshot || null;
  } catch {
    return null;
  }
}

/** 取出并清空系统通知点击后待处理的跳转链接（JSON 字符串）；没有则返回 null */
export async function consumePendingNotificationLink(): Promise<string | null> {
  const harmony = getHarmonyBridge();
  if (harmony) {
    try {
      const link = harmony.consumePendingLink();
      return link || null;
    } catch {
      return null;
    }
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return null;
  try {
    const result = await plugin.consumePendingLink();
    return result?.link || null;
  } catch {
    return null;
  }
}

function base64ToBytes(base64: string): Uint8Array<ArrayBuffer> {
  const binary = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function base64ToBlob(base64: string, mimeType: string): Blob {
  return new Blob([base64ToBytes(base64)], { type: mimeType });
}

export interface NativeRecordingHandle {
  stop(): Promise<Blob>;
  cancel(): void;
}

export interface NativeVoiceStreamHandle {
  /** 取出自上次调用以来采集到的 PCM16LE 字节（16kHz 单声道） */
  pull(): Promise<Uint8Array>;
  /** 停止采集并返回剩余 PCM 字节 */
  stop(): Promise<Uint8Array>;
}

const HARMONY_VOICE_START_TIMEOUT_MS = 60000;
const HARMONY_VOICE_POLL_MS = 100;

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function harmonyVoiceStartError(status: string): Error {
  if (status === "permission_denied") {
    return new Error("没有麦克风权限，请在系统设置中允许使用麦克风");
  }
  if (status.startsWith("error:")) {
    const message = status.slice("error:".length);
    return new Error(message || "无法开始录音");
  }
  return new Error("无法开始录音");
}

/**
 * HarmonyOS 原生流式录音（电话模式）：明文 HTTP 页面没有 getUserMedia，
 * 由 HAP 的 AudioCapturer 采集 16kHz 单声道 PCM16，前端轮询拉取增量。
 */
async function startHarmonyVoiceStream(
  bridge: HarmonyTulipNative
): Promise<NativeVoiceStreamHandle> {
  if (typeof bridge.startVoiceStream !== "function") {
    throw new Error("当前 App 版本不支持电话模式，请更新到最新版本");
  }
  let status = bridge.startVoiceStream() || "";
  const deadline = Date.now() + HARMONY_VOICE_START_TIMEOUT_MS;
  while (status !== "capturing") {
    if (
      status === "permission_denied" ||
      status.startsWith("error:") ||
      (status !== "starting" && status !== "requesting_permission" && status !== "idle")
    ) {
      try {
        bridge.stopVoiceStream?.();
      } catch {
        // 忽略
      }
      throw harmonyVoiceStartError(status);
    }
    if (Date.now() > deadline) {
      try {
        bridge.stopVoiceStream?.();
      } catch {
        // 忽略
      }
      throw new Error("录音启动超时，请重试");
    }
    await delay(HARMONY_VOICE_POLL_MS);
    status = bridge.getVoiceStreamStatus?.() || "";
  }
  let finished = false;
  return {
    async pull(): Promise<Uint8Array> {
      if (finished) return new Uint8Array(0);
      const base64 = bridge.pullVoiceChunk?.() || "";
      return base64 ? base64ToBytes(base64) : new Uint8Array(0);
    },
    async stop(): Promise<Uint8Array> {
      if (finished) return new Uint8Array(0);
      finished = true;
      try {
        const base64 = bridge.stopVoiceStream?.() || "";
        return base64 ? base64ToBytes(base64) : new Uint8Array(0);
      } catch {
        return new Uint8Array(0);
      }
    },
  };
}

/**
 * 原生流式录音（电话模式）：Android 用 AudioRecord（LocalNotify 插件），
 * HarmonyOS 用 AudioCapturer（window.TulipNative），连续采集 16kHz 单声道 PCM16，
 * 前端轮询 pull() 取回增量 PCM 做本地断句（VAD）。
 * 非 Android / HarmonyOS 原生环境返回 null。
 */
export async function startNativeVoiceStream(): Promise<NativeVoiceStreamHandle | null> {
  const harmony = getHarmonyBridge();
  if (harmony && typeof harmony.startVoiceStream === "function") {
    return startHarmonyVoiceStream(harmony);
  }
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return null;
  if (typeof plugin.startVoiceStream !== "function") {
    throw new Error("当前 App 版本不支持电话模式，请更新到最新版本");
  }
  try {
    await plugin.startVoiceStream();
  } catch (error) {
    const message = error instanceof Error ? error.message : "";
    if (/not implemented/i.test(message)) {
      throw new Error("当前 App 版本不支持电话模式，请更新到最新版本");
    }
    throw error instanceof Error ? error : new Error("无法开始录音");
  }
  let finished = false;
  return {
    async pull(): Promise<Uint8Array> {
      if (finished) return new Uint8Array(0);
      const result = await plugin.pullVoiceChunk();
      if (result?.error) throw new Error(result.error);
      if (result?.active === false) {
        throw new Error("麦克风采集中断，请检查是否被其他应用占用");
      }
      if (!result?.pcmBase64) return new Uint8Array(0);
      return base64ToBytes(result.pcmBase64);
    },
    async stop(): Promise<Uint8Array> {
      if (finished) return new Uint8Array(0);
      finished = true;
      try {
        const result = await plugin.stopVoiceStream();
        return result?.pcmBase64 ? base64ToBytes(result.pcmBase64) : new Uint8Array(0);
      } catch {
        return new Uint8Array(0);
      }
    },
  };
}

/**
 * Android 原生录音兜底：远程加载的是明文 HTTP 页面，WebView 没有 getUserMedia，
 * 改由 LocalNotify 插件的 AudioRecord 录成 16kHz 单声道 WAV（base64 回传）。
 * 非 Android 原生环境返回 null。
 */
export async function startNativeVoiceCapture(): Promise<NativeRecordingHandle | null> {
  const plugin = (await getAndroidPlugin())?.plugin;
  if (!plugin) return null;
  try {
    await plugin.startVoiceCapture();
  } catch (error) {
    // 把原生侧的中文错误信息透传出去（如没有麦克风权限）
    throw error instanceof Error ? error : new Error("无法开始录音");
  }
  let finished = false;
  return {
    async stop(): Promise<Blob> {
      if (finished) throw new Error("录音已结束");
      finished = true;
      const result = await plugin.stopVoiceCapture();
      if (!result?.wavBase64) {
        throw new Error("没有录到声音，请靠近麦克风再试一次");
      }
      return base64ToBlob(result.wavBase64, "audio/wav");
    },
    cancel(): void {
      if (finished) return;
      finished = true;
      try {
        void plugin.cancelVoiceCapture();
      } catch {
        // 忽略
      }
    },
  };
}
