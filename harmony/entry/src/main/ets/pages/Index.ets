import { common, abilityAccessCtrl, Permissions, PermissionRequestResult } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { picker } from '@kit.CoreFileKit';
import { photoAccessHelper } from '@kit.MediaLibraryKit';
import { webview } from '@kit.ArkWeb';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { TulipNativeBridge } from '../common/TulipNativeBridge';
import { readPrefString, writePrefString } from '../common/NotificationSync';

// 与 Android 端保持一致的站点地址；切换到 HTTPS 域名后同步修改这里
const APP_URL: string = 'http://47.93.205.87/';
const DOMAIN: number = 0x0000;
const TAG: string = 'TulipAgent';

@Entry
@Component
struct Index {
  controller: webview.WebviewController = new webview.WebviewController();
  private nativeBridge: TulipNativeBridge = new TulipNativeBridge();
  // 点击系统通知打开 App 时由 EntryAbility 写入的待处理跳转链接
  @StorageLink('pendingLink') @Watch('onPendingLinkChanged') pendingLink: string = '';
  @State loadError: boolean = false;
  @State isLoading: boolean = true;

  aboutToAppear(): void {
    const context = this.getAbilityContext();
    this.nativeBridge.setContext(context);
    this.requestMicrophonePermissionOnLaunch(context);
  }

  /**
   * App 启动后主动向系统申请麦克风权限（电话模式实时语音需要）。
   * 每次安装只自动弹窗一次；若用户拒绝，之后进入电话模式时仍会再次申请。
   */
  private async requestMicrophonePermissionOnLaunch(context: common.UIAbilityContext): Promise<void> {
    try {
      const atManager = abilityAccessCtrl.createAtManager();
      const tokenId: number = context.applicationInfo.accessTokenId;
      if (atManager.checkAccessTokenSync(tokenId, 'ohos.permission.MICROPHONE')
        === abilityAccessCtrl.GrantStatus.PERMISSION_GRANTED) {
        return;
      }
      const asked: string = await readPrefString(context, 'mic_permission_asked', '');
      if (asked.length > 0) {
        return;
      }
      const permissions: Array<Permissions> = ['ohos.permission.MICROPHONE'];
      const result: PermissionRequestResult = await atManager.requestPermissionsFromUser(context, permissions);
      hilog.info(DOMAIN, TAG, 'Microphone permission results: %{public}s', JSON.stringify(result.authResults));
      await writePrefString(context, 'mic_permission_asked', '1');
    } catch (err) {
      const error = err as BusinessError;
      hilog.warn(DOMAIN, TAG, 'Request microphone permission failed: %{public}s', JSON.stringify(error));
    }
  }

  // ArkWeb 返回的资源类型是 ProtectedResourceType 枚举值（TYPE_AUDIO_CAPTURE），
  // 同时兼容小写写法，避免不同版本返回值差异导致一律拒绝
  private isAudioCaptureResource(resource: string): boolean {
    return resource === 'TYPE_AUDIO_CAPTURE' || resource === 'audioCapture';
  }

  onPendingLinkChanged(): void {
    const link = this.pendingLink;
    if (link.length === 0) {
      return;
    }
    this.dispatchNotificationLink(link);
  }

  // 把通知跳转链接派发给网页（页面里的 window 监听器会负责跳转到对应模块）
  private dispatchNotificationLink(link: string): void {
    try {
      const js = "(function(){try{window.dispatchEvent(new CustomEvent('tulip:open-notification-link',{detail:"
        + JSON.stringify(link)
        + "}));}catch(e){}})()";
      this.controller.runJavaScript(js);
    } catch (err) {
      const error = err as BusinessError;
      hilog.error(DOMAIN, TAG, 'Dispatch notification link failed: %{public}s', JSON.stringify(error));
    }
  }

  // 网页请求麦克风（聊天语音输入）时向系统申请权限并授权给 ArkWeb
  private handlePermissionRequest(event: OnPermissionRequestEvent): void {
    if (!event) {
      return;
    }
    const resources: Array<string> = event.request.getAccessibleResource();
    const audioResources: Array<string> = resources.filter((resource: string) =>
      this.isAudioCaptureResource(resource)
    );
    if (audioResources.length === 0) {
      event.request.deny();
      return;
    }
    const context = this.getAbilityContext();
    const atManager = abilityAccessCtrl.createAtManager();
    try {
      const tokenId: number = context.applicationInfo.accessTokenId;
      if (atManager.checkAccessTokenSync(tokenId, 'ohos.permission.MICROPHONE')
        === abilityAccessCtrl.GrantStatus.PERMISSION_GRANTED) {
        event.request.grant(audioResources);
        return;
      }
    } catch (err) {
      const error = err as BusinessError;
      hilog.warn(DOMAIN, TAG, 'Check microphone permission failed: %{public}s', JSON.stringify(error));
    }
    const permissions: Array<Permissions> = ['ohos.permission.MICROPHONE'];
    atManager.requestPermissionsFromUser(context, permissions)
      .then((result: PermissionRequestResult) => {
        if (result.authResults.length > 0 && result.authResults[0] === 0) {
          event.request.grant(audioResources);
        } else {
          event.request.deny();
        }
      })
      .catch((err: BusinessError) => {
        hilog.error(DOMAIN, TAG, 'Microphone permission failed: %{public}s', JSON.stringify(err));
        event.request.deny();
      });
  }

  // 硬件返回键：优先回退 WebView 历史，没有历史时交给系统（退到后台）
  onBackPress(): boolean {
    try {
      if (this.controller.accessBackward()) {
        this.controller.backward();
        return true;
      }
    } catch (err) {
      const error = err as BusinessError;
      hilog.error(DOMAIN, TAG, 'WebView back failed: %{public}s', JSON.stringify(error));
    }
    return false;
  }

  private getAbilityContext(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private reload(): void {
    this.loadError = false;
    this.isLoading = true;
    try {
      this.controller.loadUrl(APP_URL);
    } catch (err) {
      const error = err as BusinessError;
      hilog.error(DOMAIN, TAG, 'Reload failed: %{public}s', JSON.stringify(error));
      this.loadError = true;
    }
  }

  // 网页内触发的文件下载（聊天附件等）交给系统浏览器打开，由浏览器负责保存
  private openInBrowser(url: string): void {
    const context = this.getAbilityContext();
    context.startAbility({
      action: 'ohos.want.action.viewData',
      uri: url
    }).catch((err: BusinessError) => {
      hilog.error(DOMAIN, TAG, 'Failed to open url in browser: %{public}s', JSON.stringify(err));
    });
  }

  // 网页 <input type="file"> 的文件选择：图片走图库选择器，其他文件走文件选择器
  private pickFiles(event: OnShowFileSelectorEvent): void {
    const fileSelector = event.fileSelector;
    const result: FileSelectorResult = event.result;
    const acceptTypes: Array<string> = fileSelector.getAcceptType();
    const wantsImage: boolean = acceptTypes.some((type: string) => type.startsWith('image/'));
    const multiple: boolean = fileSelector.getMode() === FileSelectorMode.FileOpenMultipleMode;
    const maxCount: number = multiple ? 6 : 1;

    if (wantsImage) {
      const photoPicker = new photoAccessHelper.PhotoViewPicker();
      const options = new photoAccessHelper.PhotoSelectOptions();
      options.MIMEType = photoAccessHelper.PhotoViewMIMETypes.IMAGE_TYPE;
      options.maxSelectNumber = maxCount;
      photoPicker.select(options).then((selectResult: photoAccessHelper.PhotoSelectResult) => {
        if (selectResult.photoUris.length === 0) {
          result.handleFileList([]);
        } else {
          result.handleFileList(selectResult.photoUris);
        }
      }).catch((err: BusinessError) => {
        hilog.error(DOMAIN, TAG, 'Photo picker failed: %{public}s', JSON.stringify(err));
        result.handleFileList([]);
      });
      return;
    }

    const documentPicker = new picker.DocumentViewPicker(this.getAbilityContext());
    const options = new picker.DocumentSelectOptions();
    options.maxSelectNumber = maxCount;
    documentPicker.select(options).then((uris: Array<string>) => {
      if (uris.length === 0) {
        result.handleFileList([]);
      } else {
        result.handleFileList(uris);
      }
    }).catch((err: BusinessError) => {
      hilog.error(DOMAIN, TAG, 'Document picker failed: %{public}s', JSON.stringify(err));
      result.handleFileList([]);
    });
  }

  build() {
    Stack() {
      Web({ src: APP_URL, controller: this.controller })
        .width('100%')
        .height('100%')
        .backgroundColor('#FFFFFF')
        .javaScriptAccess(true)
        .domStorageAccess(true)
        .databaseAccess(true)
        .fileAccess(true)
        .mixedMode(MixedMode.All)
        .javaScriptProxy({
          object: this.nativeBridge,
          name: 'TulipNative',
          methodList: [
            'saveAuth',
            'clearAuth',
            'showNotification',
            'requestNotificationPermission',
            'saveOfflineSnapshot',
            'getOfflineSnapshot',
            'startBackgroundSync',
            'stopBackgroundSync',
            'consumePendingLink',
            'startVoiceStream',
            'getVoiceStreamStatus',
            'pullVoiceChunk',
            'stopVoiceStream'
          ],
          controller: this.controller
        })
        .onPermissionRequest((event: OnPermissionRequestEvent) => {
          this.handlePermissionRequest(event);
        })
        .onPageBegin(() => {
          this.isLoading = true;
        })
        .onPageEnd(() => {
          this.isLoading = false;
        })
        .onErrorReceive((event: OnErrorReceiveEvent) => {
          if (event && event.request.isMainFrame()) {
            hilog.error(DOMAIN, TAG, 'Page load failed: %{public}s',
              event.error ? event.error.getErrorInfo() : 'unknown error');
            this.loadError = true;
            this.isLoading = false;
          }
        })
        .onDownloadStart((event: OnDownloadStartEvent) => {
          if (event && event.url) {
            this.openInBrowser(event.url);
          }
        })
        .onShowFileSelector((event: OnShowFileSelectorEvent): boolean => {
          if (!event) {
            return false;
          }
          this.pickFiles(event);
          return true;
        })

      if (this.isLoading && !this.loadError) {
        Column() {
          LoadingProgress()
            .width(40)
            .height(40)
            .color('#C2185B')
          Text('正在加载…')
            .fontSize(14)
            .fontColor('#666666')
            .margin({ top: 12 })
        }
        .justifyContent(FlexAlign.Center)
        .width('100%')
        .height('100%')
        .backgroundColor('#FFFFFF')
      }

      if (this.loadError) {
        Column() {
          Text('无法连接服务器')
            .fontSize(18)
            .fontWeight(FontWeight.Bold)
            .fontColor('#222222')
          Text('请检查网络后重试')
            .fontSize(14)
            .fontColor('#666666')
            .margin({ top: 8 })
          Button('重试')
            .margin({ top: 20 })
            .onClick(() => {
              this.reload();
            })
        }
        .justifyContent(FlexAlign.Center)
        .width('100%')
        .height('100%')
        .backgroundColor('#FFFFFF')
      }
    }
    .width('100%')
    .height('100%')
  }
}
