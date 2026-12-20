# Android App（Capacitor 远程加载 + 应用内自更新）

前端在保留 Web 部署的前提下，通过 Capacitor 打包成 Android App。当前采用**远程加载**模式：
App 内的 WebView 直接打开公网部署的前端，因此前端改动重新部署后 App 自动生效，无需重新打包。
原生壳支持**应用内自更新**：启动时检查服务端版本清单，提示后下载新 APK 并调起系统安装器。

```
frontend/
├── capacitor.config.ts          # App 配置（appId / 远程地址 / 明文 HTTP / 错误页）
├── android-web/index.html       # 服务器不可达时的本地兜底页
├── scripts/generate-android-assets.mjs   # 用原版 logo 生成图标与启动图（sharp）
└── android/                     # Capacitor 生成的安卓工程（可用 Android Studio 打开）
    ├── version.properties       # 版本号（VERSION_CODE / VERSION_NAME）
    ├── keystore.properties      # 本机发布签名配置（不提交）
    └── keystore/                # 发布签名 keystore（不提交，务必备份）
```

## App 信息

| 项 | 值 |
|---|---|
| 应用名 | TulipAgent |
| 包名 | `com.tulipagent.app` |
| 加载地址 | `http://47.93.205.87/`（见 `frontend/capacitor.config.ts`） |
| 版本 | `frontend/android/version.properties`（当前 versionCode 3 / versionName 1.2） |
| 签名 | release 签名（`frontend/android/keystore/tulipagent-release.jks`，不进仓库） |
| 网络 | 允许明文 HTTP（后端与前端暂未配置 SSL） |
| 图标 / 启动图 | 原版 logo（`src/app/icon.png`，脚本会自动清理棋盘格背景与水印） |

## 签名与自更新（重要）

应用内自更新的前提是**固定签名 + 递增 versionCode**：

- Android 只允许「同包名 + 同签名 + versionCode 更高」的 APK 覆盖安装。
- 发布 keystore 在 `frontend/android/keystore/tulipagent-release.jks`，口令在
  `frontend/android/keystore.properties`（两者都在 `.gitignore` 中，**千万不要丢**——
  丢失后已安装的 App 无法再覆盖升级，只能卸载重装并丢失本地数据）。
- 每次发布新 APK 前，先把 `frontend/android/version.properties` 里的 `VERSION_CODE` 加一。
- CI（GitHub Actions）需要配置 Secrets：`ANDROID_KEYSTORE_BASE64`（keystore 文件的 base64）、
  `ANDROID_KEYSTORE_PASSWORD`、`ANDROID_KEY_ALIAS`、`ANDROID_KEY_PASSWORD`，与
  `keystore.properties` 保持一致。
- 旧的 debug 签名安装包与新 release 签名不一致：首次需要**卸载旧 App 一次**再安装
  1.1 的 release APK，之后即可在内直接升级（应用数据会保留）。
- 首次自更新时系统会要求允许「安装未知应用」（`REQUEST_INSTALL_PACKAGES`），按弹窗提示
  去系统设置开启即可，后续更新不再询问。

## 应用内自更新工作流

1. **本地构建 release APK**：
   ```bash
   cd frontend
   npm run android:sync
   cd android && ./gradlew assembleRelease --no-daemon
   ```
   产物：`frontend/android/app/build/outputs/apk/release/app-release.apk`。
   （或走 GitHub Actions 的 `tulipagent-android-release` 工件。）
2. **发布到更新通道**：
   ```bash
   bash scripts/publish_apk.sh frontend/android/app/build/outputs/apk/release/app-release.apk \
     --changelog "本次更新内容" \
     --remote root@47.93.205.87:<服务器上的仓库目录>/data/files/releases/android
   ```
   不带 `--remote` 时只写入本地 `data/files/releases/android/`。脚本会生成
   `latest.json`（版本号 / APK 文件名 / SHA-256 / 大小 / 更新说明 / 是否强制）。
   可选参数：`--force`、`--min-version-code N`（低于该版本的客户端强制更新）。
3. **客户端检查**：App 启动后（以及回到前台超过 30 分钟时）请求
   `GET /api/app/update?platform=android&version_code=<当前版本>`，有新版本则弹窗显示
   更新说明；下载完成后校验 SHA-256、包名与 versionCode，再调起系统安装器。
   用户头像菜单里也有「检查更新」可手动触发。强制更新时弹窗不可关闭。

## 构建 APK

> 本地构建的 release 产物：`frontend/android/app/build/outputs/apk/release/app-release.apk`
> （已签名，约 4.4MB）。
> 安装方式：把 APK 传到手机后点击安装（需允许「安装未知来源应用」），或连接手机后执行：
> `"%USERPROFILE%\scoop\apps\android-clt\current\platform-tools\adb.exe" install -r frontend\android\app\build\outputs\apk\release\app-release.apk`

### 方式一：GitHub Actions（本机无需安装 Android SDK）

仓库已包含 `.github/workflows/android-build.yml`：

1. 把代码推送到 GitHub（`github` remote），并在仓库 Secrets 里配置签名信息（见上文）；
2. 打开仓库 **Actions → Build Android APK → Run workflow**（可临时覆盖 versionCode/versionName）；
3. 构建完成后在该次运行页底部下载 `tulipagent-android-release` 工件（即
   `app-release.apk`），用 `scripts/publish_apk.sh` 发布到服务器。

### 方式二：本地 Android Studio（推荐后续调试）

1. 安装 [Android Studio](https://developer.android.com/studio)（自带 JDK 与 SDK）；
2. 执行 `npm run android:open`，IDE 会自动打开 `frontend/android`；
3. 首次打开会下载 Gradle 依赖，点击 Run ▶ 即可安装到手机/模拟器；
4. 或命令行构建：`npm run android:build`，产物在
   `frontend/android/app/build/outputs/apk/debug/app-debug.apk`。

### 方式三：只装命令行工具（无 IDE）

本机已通过 Scoop 配好以下环境（记录在此，换机器可照做）：

```powershell
scoop bucket add java https://gitee.com/scoop-installer/Java   # 已有可跳过
scoop install java/zulu21-jdk            # JDK 21（JAVA_HOME 自动设置）
scoop install android-clt                # Android 命令行工具 + SDK
sdkmanager "platform-tools" "platforms;android-36" "build-tools;36.0.0"
sdkmanager --licenses                    # 一路 y
```

`frontend/android/local.properties`（gitignore，机器相关）指向 Scoop 的 SDK：

```properties
sdk.dir=C\:\\Users\\<用户名>\\scoop\\apps\\android-clt\\current
```

然后：

```bash
cd frontend
npm run android:sync
npm run android:build
```

> 本机到 GitHub 不稳定，`gradlew` 的 Gradle 发行包已改为腾讯云镜像
> （`android/gradle/wrapper/gradle-wrapper.properties`）。

## 常用命令（frontend/）

```bash
npm run android:assets   # 重新生成图标与启动图
npm run android:sync     # 把 android-web/ 与插件同步进安卓工程
npm run android:open     # 用 Android Studio 打开工程
npm run android:build    # 命令行构建 debug APK
```

## 修改服务器地址

地址写在两个地方，**必须同时修改**并重新构建 APK：

1. `frontend/capacitor.config.ts` → `server.url`
2. `frontend/android-web/index.html` → `SERVER_URL`（兜底页的「重新连接」按钮）

> 远程加载模式下地址被编进 APK，换域名 / 换 IP 需要重新打包。
> 以后配置 HTTPS 时，把地址改成 `https://你的域名/`，并可删除 `cleartext: true`
> 与 `AndroidManifest.xml` 中的 `android:usesCleartextTraffic="true"`。

## 本地通知 / 离线快照 / 语音通话（原生插件 LocalNotify）

原生壳内置本地 Capacitor 插件 `LocalNotify`（`LocalNotifyPlugin.java`），对应前端
`frontend/src/lib/native-bridge.ts`（普通浏览器中全部为空操作）：

- **系统本地通知**：网页前台轮询发现新通知时调用 `showNotification` 立即弹出系统通知；
  点击通知通过 Intent extra `tulip_link` 打开 App，`MainActivity` 派发窗口事件
  `tulip:open-notification-link`（冷启动时写入 `pending_link`，网页加载后读取）跳转到对应模块。
- **后台轮询**：登录后前端把 `apiBase` 与 token 写入原生 `SharedPreferences("tulip_native")`，
  `NotificationPoller` 通过 `AlarmManager` 约每 15 分钟唤醒 `NotificationPollReceiver`，
  拉取 `/api/notifications/?unread_only=true&limit=10`，有新的未读通知就弹系统通知（同一条只提醒一次），
  同时刷新 `/api/offline/snapshot` 离线快照。开机后自动恢复轮询（`RECEIVE_BOOT_COMPLETED`）。
- **离线快照**：服务器不可达时展示的 `android-web/index.html` 兜底页会调用
  `LocalNotify.getOfflineSnapshot()` 展示最近一次缓存的只读数据（日程、待办、纪念日、任务、
  购物、愿望、菜品、未读通知、长期记忆），所有写操作仍需联网。
- **原生录音（电话模式）**：远程加载的是明文 HTTP 页面，Android WebView 没有 `getUserMedia`；
  电话模式改由 `VoiceCapture` 使用 `AudioRecord` 持续采集 16kHz 单声道 16-bit PCM（优先
  `VOICE_COMMUNICATION` 音源以启用系统回声消除，AI 播报时可直接开口打断），网页通过
  `startVoiceStream` / `pullVoiceChunk`（约每 80ms 取一次增量）/ `stopVoiceStream` 拉取 PCM，
  在本地断句（VAD）后把每段语音封装成 WAV 上传到 `/api/voice/transcribe`。
  旧的一次性接口 `startVoiceCapture` / `stopVoiceCapture` 仍保留；TTS 播报走网页 `Audio`，不受影响。
- **新权限**：`POST_NOTIFICATIONS`（Android 13+ 运行时权限，安装后首次启动由前端
  `NativePermissionGate` 自动申请一次；被拒绝后打开通知中心点击铃铛可再次申请）、
  `RECEIVE_BOOT_COMPLETED`、`RECORD_AUDIO`、`MODIFY_AUDIO_SETTINGS`、
  `ACCESS_NETWORK_STATE`（WebView 的 `navigator.onLine` 离线检测需要该权限）。
- 升级到 1.2 需重新构建并发布 APK（`VERSION_CODE` 已递增到 3）。

## 工作原理与注意事项

- App 页面来源就是 `http://47.93.205.87`，API 使用同源相对路径 `/api/...`，
  因此**不需要修改后端 CORS**，也不需要处理跨域。
- Android 9+ 默认禁止明文 HTTP：已通过 `cleartext: true` +
  `AndroidManifest.xml` 的 `android:usesCleartextTraffic="true"` 放行。
- 服务器不可达时展示 `android-web/index.html`（由 `server.errorPath` 指定）。
- Web 端登录态存在 WebView 的 localStorage（按 origin 隔离）；服务地址变更 = 登录态失效，
  重新输入令牌即可。
- 硬件返回键（含全面屏手势返回）：优先关闭当前弹窗/浮层；没有弹窗时逐级返回
  （商家管理 → 点菜、功能模块 → 工作台 → 聊天）；再按 WebView 历史后退；
  根页面再按会退到后台而不销毁 App，重新打开可继续之前的页面。
  该逻辑在原生壳里（`MainActivity.java`），修改后需要重新打包 APK。
- 菜品图片上传：前端会先把手机照片压缩到 1MB 以内再上传（`frontend/src/lib/image-utils.ts`），
  避免被 Nginx 默认的 `client_max_body_size 1m` 以 413 拒绝；后端按文件头识别图片格式，
  不依赖安卓返回的 MIME。还需要让 `/files/` 能访问到后端：Nginx 直接转发，或使用新版前端
  （经 `BACKEND_INTERNAL_URL` 在 Next.js 内部转发），详见
  [docker-deployment.md](docker-deployment.md#nginx-反向代理可选)。
  暂不支持 HEIC / HEIF 相册格式，选择时会提示切换为 JPG（或在相机设置中关闭「高效图片」）。
- 当前为明文 HTTP 部署，token 与聊天数据在公网以明文传输，建议尽快配置域名 + HTTPS。

## 更新流程

| 改动 | 是否需要发新 APK |
|---|---|
| Web 前端（页面、组件、样式） | 否，重新部署前端即可（远程加载） |
| 原生壳（Capacitor 配置、插件、权限、图标） | 是：递增 `version.properties` 的 `VERSION_CODE` → 构建 release APK → `scripts/publish_apk.sh` 发布 |
| 服务器地址 | 是（远程加载地址编进 APK） |

发布后已安装的旧版 App 会在下次启动时收到更新提示并自助升级（见「应用内自更新工作流」）。
