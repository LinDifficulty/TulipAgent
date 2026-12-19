import { common } from '@kit.AbilityKit';
import { notificationManager } from '@kit.NotificationKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import {
  bumpLastNotifiedId,
  getNativePref,
  pollNativeOnce,
  publishLocalNotification,
  removePrefKeys,
  startBackgroundSync,
  stopBackgroundSync,
  writePrefNumber,
  writePrefString
} from './NotificationSync';

const DOMAIN: number = 0x0000;
const TAG: string = 'TulipNative';

/**
 * 注入到网页 window.TulipNative 的原生桥接对象（Index.ets 的 javaScriptProxy）。
 * 方法均为同步调用；内部异步操作（通知发布、偏好写入）自行处理错误。
 * 与前端 lib/native-bridge.ts 的 HarmonyTulipNative 接口一一对应。
 */
export class TulipNativeBridge {
  private context: common.UIAbilityContext | null = null;
  private snapshot: string = '';
  private snapshotLoaded: boolean = false;

  setContext(context: common.UIAbilityContext): void {
    this.context = context;
    this.loadCachedSnapshot();
  }

  private async loadCachedSnapshot(): Promise<void> {
    if (this.snapshotLoaded || this.context === null) {
      return;
    }
    this.snapshotLoaded = true;
    try {
      const pref = await getNativePref(this.context);
      const value = await pref.get('offline_snapshot', '');
      if (typeof value === 'string' && this.snapshot.length === 0) {
        this.snapshot = value;
      }
    } catch (err) {
      hilog.warn(DOMAIN, TAG, 'load snapshot failed: %{public}s', JSON.stringify(err));
    }
  }

  /** 保存登录态并启动后台通知轮询（由 OfflineGate 在登录后调用） */
  saveAuth(apiBase: string, token: string): void {
    if (this.context === null || token.length === 0) {
      return;
    }
    const ctx = this.context;
    writePrefString(ctx, 'api_base', apiBase);
    writePrefString(ctx, 'token', token);
    startBackgroundSync();
    pollNativeOnce(ctx).catch((err: Error) => {
      hilog.warn(DOMAIN, TAG, 'initial poll failed: %{public}s', err.message);
    });
  }

  /** 退出登录：停止后台任务并清空本地令牌与缓存 */
  clearAuth(): void {
    if (this.context === null) {
      return;
    }
    stopBackgroundSync();
    this.snapshot = '';
    removePrefKeys(this.context, ['token', 'api_base', 'offline_snapshot', 'offline_saved_at', 'last_notified_id']);
  }

  /** 前台发现新通知时立即弹一条系统通知，并推进水位避免与后台轮询重复 */
  showNotification(id: number, title: string, body: string, linkJson: string): void {
    if (this.context === null) {
      return;
    }
    const ctx = this.context;
    publishLocalNotification(ctx, id, title, body, linkJson).then((ok: boolean) => {
      if (ok && id > 0) {
        bumpLastNotifiedId(ctx, id);
      }
    }).catch(() => {
    });
  }

  /** 请求开启系统通知权限（会弹出系统授权弹窗） */
  requestNotificationPermission(): void {
    if (this.context === null) {
      return;
    }
    notificationManager.requestEnableNotification(this.context).catch((err: BusinessError) => {
      hilog.warn(DOMAIN, TAG, 'requestEnableNotification failed: %{public}s', JSON.stringify(err));
    });
  }

  saveOfflineSnapshot(json: string): void {
    if (this.context === null) {
      return;
    }
    this.snapshot = json;
    writePrefString(this.context, 'offline_snapshot', json);
    writePrefNumber(this.context, 'offline_saved_at', Date.now());
  }

  getOfflineSnapshot(): string {
    return this.snapshot;
  }

  startBackgroundSync(): void {
    startBackgroundSync();
  }

  stopBackgroundSync(): void {
    stopBackgroundSync();
  }

  /** 取出（并清空）系统通知点击带来的跳转链接；由 EntryAbility 写入 AppStorage */
  consumePendingLink(): string {
    const link = AppStorage.get<string>('pendingLink');
    if (link === undefined || link.length === 0) {
      return '';
    }
    AppStorage.setOrCreate('pendingLink', '');
    return link;
  }
}
