# HarmonyOS NEXT App（ArkWeb 混合壳）

`harmony/` 是 TulipAgent 的 HarmonyOS NEXT（纯血鸿蒙）Stage 模型工程。当前为**远程加载混合壳**：
用 ArkWeb 组件加载公网部署的前端（与 Android 端远程加载同一个地址），因此前端改动重新部署后
HAP 内自动生效，无需重新打包。

```
harmony/
├── AppScope/
│   ├── app.json5                      # bundleName=com.tulipagent.app、版本号、应用图标/名称
│   └── resources/base/...
├── entry/src/main/
│   ├── module.json5                   # EntryAbility、WorkScheduler 扩展、权限、pages 入口
│   ├── ets/entryability/EntryAbility.ets
│   ├── ets/pages/Index.ets            # ArkWeb 壳：URL、返回键、文件选择、下载、加载失败重试、JS 桥接
│   ├── ets/common/NotificationSync.ets     # 通知轮询、系统通知发布、离线快照、WorkScheduler 调度
│   ├── ets/common/TulipNativeBridge.ets    # window.TulipNative 原生桥接实现
│   ├── ets/workability/EntryWorkScheduler.ets  # 后台定时轮询（WorkSchedulerExtensionAbility）
│   └── resources/base/...
├── build-profile.json5                # modelVersion 6.0.0 / 编译 SDK API 26 / min API 12
├── oh-package.json5
├── hvigor/hvigor-config.json5
└── hvigorfile.ts
```

## 已实现能力

| 项 | 说明 |
|---|---|
| 页面加载 | `Web` 组件加载 `http://47.93.205.87/`（明文 HTTP 在 HarmonyOS 默认允许） |
| 登录态 | 已开启 `domStorageAccess(true)`，网页 `localStorage` 里的 token 可持久化 |
| 文件上传 | `onShowFileSelector`：图片走 `photoAccessHelper.PhotoViewPicker`，其他文件走 `DocumentViewPicker`，最多 6 个 |
| 文件下载 | `onDownloadStart` 交给系统浏览器打开下载链接 |
| 返回键 | `onBackPress` 优先回退 WebView 历史，没有历史则退到后台 |
| 加载失败 | 主文档加载失败时显示「无法连接服务器 + 重试」遮罩 |
| 原生桥接 | `javaScriptProxy` 注入 `window.TulipNative`：保存/清除登录态、弹系统通知、请求通知权限、保存/读取离线快照、启停后台同步、取出通知跳转链接 |
| 本地通知 | 网页前台发现新通知时调用 `TulipNative.showNotification` 立即弹系统通知；点击通知通过 Want 参数 `link` 打开 App 并跳转到对应模块 |
| 后台轮询 | `WorkSchedulerExtensionAbility`（约每 30 分钟）拉取 `/api/notifications/?unread_only=true` 并弹系统通知，同时刷新 `/api/offline/snapshot` 离线快照 |
| 离线快照 | 登录后由网关注入 token，定时把只读快照写入 `preferences`（`tulip_native`），断网时仍可读取缓存 |
| 语音通话（电话模式） | App 启动时主动申请 `ohos.permission.MICROPHONE`；`onPermissionRequest` 处理 ArkWeb 的 `TYPE_AUDIO_CAPTURE` 请求并授权给网页。明文 HTTP 页面没有 `getUserMedia`，改由 `VoiceCapture.ets`（AudioCapturer）原生采集 16kHz 单声道 PCM，通过 `window.TulipNative.startVoiceStream / getVoiceStreamStatus / pullVoiceChunk / stopVoiceStream` 供前端轮询并本地断句（与 Android 端一致） |
| 权限 | `ohos.permission.INTERNET`、`ohos.permission.GET_NETWORK_INFO`（使 ArkWeb 的 `navigator.onLine` 正常，避免一直显示离线）、`ohos.permission.MICROPHONE`（电话模式语音通话）、`ohos.permission.KEEP_BACKGROUND_RUNNING`（后台轮询） |

> 离线与推送说明：远程加载模式下 App 依赖网络才能打开网页；离线查看仅限已缓存的只读快照，
> 所有写操作与共享功能仍需在线。HarmonyOS NEXT 没有应用内自更新能力，App 壳更新需要重新签名安装。

## 图标

应用图标与启动图由 `frontend/scripts/generate-harmony-assets.mjs` 从原版 logo（`frontend/src/app/icon.png`）生成：

```bash
cd frontend
npm run harmony:assets
```

输出 `harmony/AppScope/resources/base/media/{background,foreground}.png`（1024×1024 分层图标，
白底 + 居中 tulip logo）和 `harmony/entry/src/main/resources/base/media/startIcon.png`（512×512）。
修改图标后重新执行 `bash scripts/build_hap.sh release` 即可。

## 构建（未签名）

### DevEco Studio（推荐，签名也在这里配）

1. 用 DevEco Studio 打开 `harmony/` 目录，等待 Sync 完成；
2. 菜单 **Build → Build Hap(s)/APP(s) → Build Hap(s)**；
3. 未配置签名时产物为未签名 HAP：
   `harmony/entry/build/default/outputs/default/entry-default-unsigned.hap`。

> 需要装到真机时，在 **File → Project Structure → Signing Configs** 勾选自动签名
> （需要登录华为开发者账号并连接设备），再重新 Build 即可；签名配置会写入
> `harmony/build-profile.json5`，签名证书/口令不要提交进仓库。

### 命令行（本机已安装 DevEco Studio）

```bash
bash scripts/build_hap.sh release   # 或 debug
# 产物复制到 dist/TulipAgent-<versionName>-<buildMode>-unsigned.hap
```

脚本使用 DevEco Studio 自带的 HarmonyOS SDK 与 hvigor
（`DEVECO_HOME` 默认 `/c/Program Files/Huawei/DevEco Studio`，可用环境变量覆盖），
工程配置：`modelVersion 6.0.0`、`compatibleSdkVersion 5.0.0(12)`、`targetSdkVersion 26.0.1`、
`compileSdkVersion` 使用 DevEco 内置 SDK（26.0.1）。

## 修改服务器地址

地址常量在 `harmony/entry/src/main/ets/pages/Index.ets` 的 `APP_URL`，修改后需重新构建 HAP。
以后切换 HTTPS 域名时同步修改这里。

## 已知限制 / 后续可做

- 远程加载模式**不能离线冷启动**；离线需要把静态前端资源打进 HAP 的 `rawfile`，再用 `resource://rawfile` 加载（同时需要显式配置后端 API 地址）。
- 已实现 WorkScheduler 后台轮询 + `notificationManager` 系统通知 + 离线快照缓存；尚未接入华为 Push Kit 远程推送（需要 AGC 应用与签名配置）。
- 应用内自更新不可用（HarmonyOS NEXT 不允许应用自行安装 HAP，壳更新需要重新签名安装；后续可只热更新 Web 静态包）。
- 电话模式的实时语音采集：明文 HTTP 站点在 ArkWeb 中不是安全上下文（没有 `navigator.mediaDevices`），由 HAP 原生 `AudioCapturer` 采集 16kHz 单声道 PCM（`common/VoiceCapture.ets`）兜底；TTS 播报走网页 WebSocket + Web Audio，不受影响。
- 下载的文件由系统浏览器保存，不在 App 内展示下载进度。
