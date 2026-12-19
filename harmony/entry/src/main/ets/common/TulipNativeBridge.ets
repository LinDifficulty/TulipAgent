import { abilityAccessCtrl, common, Permissions, PermissionRequestResult } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { notificationManager } from '@kit.NotificationKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { VoiceCapture } from './VoiceCapture';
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
  private voiceCapture: VoiceCapture = new VoiceCapture();
  private micPermissionState: string = 'unknown';
  private voiceSession: number = 0;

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

  // ===== 电话模式：原生流式录音（明文 HTTP 页面没有 getUserMedia，对应 Android 的 VoiceCapture） =====

  /** 启动 16kHz 单声道 PCM 采集；未授权时先弹系统授权框，返回初始状态 */
  startVoiceStream(): string {
    if (this.context === null) {
      return 'error:当前环境不支持录音';
    }
    if (this.voiceCapture.isCapturing()) {
      return 'capturing';
    }
    if (this.voiceCapture.getState() === 'starting') {
      return 'starting';
    }
    const session = ++this.voiceSession;
    const atManager = abilityAccessCtrl.createAtManager();
    if (this.hasMicrophonePermission(atManager)) {
      this.micPermissionState = 'granted';
      this.startVoiceCaptureInternal();
      return 'starting';
    }
    this.requestMicrophonePermission(atManager, session);
    return 'requesting_permission';
  }

  /** 当前录音状态：idle / starting / capturing / requesting_permission / permission_denied / error:... */
  getVoiceStreamStatus(): string {
    if (this.micPermissionState === 'denied') {
      return 'permission_denied';
    }
    if (this.micPermissionState === 'requesting' && this.voiceCapture.getState() === 'idle') {
      return 'requesting_permission';
    }
    const state = this.voiceCapture.getState();
    if (state === 'error') {
      return 'error:' + this.voiceCapture.getErrorMessage();
    }
    return state;
  }

  /** 拉取自上次调用以来采集到的 PCM（base64），没有数据返回空字符串 */
  pullVoiceChunk(): string {
    const pcm = this.voiceCapture.drain();
    if (pcm.length === 0) {
      return '';
    }
    return new util.Base64Helper().encodeToStringSync(pcm);
  }

  /** 停止采集并返回剩余 PCM（base64） */
  stopVoiceStream(): string {
    this.voiceSession += 1;
    this.micPermissionState = 'unknown';
    const pcm = this.voiceCapture.stop();
    if (pcm.length === 0) {
      return '';
    }
    return new util.Base64Helper().encodeToStringSync(pcm);
  }

  private hasMicrophonePermission(atManager: abilityAccessCtrl.AtManager): boolean {
    if (this.context === null) {
      return false;
    }
    try {
      const tokenId: number = this.context.applicationInfo.accessTokenId;
      return atManager.checkAccessTokenSync(tokenId, 'ohos.permission.MICROPHONE')
        === abilityAccessCtrl.GrantStatus.PERMISSION_GRANTED;
    } catch (err) {
      const error = err as BusinessError;
      hilog.warn(DOMAIN, TAG, 'Check microphone permission failed: %{public}s', JSON.stringify(error));
      return false;
    }
  }

  private requestMicrophonePermission(atManager: abilityAccessCtrl.AtManager, session: number): void {
    if (this.context === null) {
      return;
    }
    const context = this.context;
    this.micPermissionState = 'requesting';
    const permissions: Array<Permissions> = ['ohos.permission.MICROPHONE'];
    atManager.requestPermissionsFromUser(context, permissions)
      .then((result: PermissionRequestResult) => {
        if (session !== this.voiceSession) {
          return;
        }
        if (result.authResults.length > 0 && result.authResults[0] === 0) {
          this.micPermissionState = 'granted';
          this.startVoiceCaptureInternal();
        } else {
          this.micPermissionState = 'denied';
        }
      })
      .catch((err: BusinessError) => {
        if (session !== this.voiceSession) {
          return;
        }
        hilog.warn(DOMAIN, TAG, 'Request microphone permission failed: %{public}s', JSON.stringify(err));
        if (this.hasMicrophonePermission(atManager)) {
          this.micPermissionState = 'granted';
          this.startVoiceCaptureInternal();
        } else {
          this.micPermissionState = 'denied';
        }
      });
  }

  private startVoiceCaptureInternal(): void {
    if (this.voiceCapture.isCapturing() || this.voiceCapture.getState() === 'starting') {
      return;
    }
    this.voiceCapture.start().catch((err: BusinessError) => {
      hilog.warn(DOMAIN, TAG, 'Start voice capture failed: %{public}s', JSON.stringify(err));
    });
  }
}
