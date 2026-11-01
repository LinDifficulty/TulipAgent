# Android App（Capacitor 远程加载）

前端在保留 Web 部署的前提下，通过 Capacitor 打包成 Android App。当前采用**远程加载**模式：
App 内的 WebView 直接打开公网部署的前端，因此前端改动重新部署后 App 自动生效，无需重新打包。

```
frontend/
├── capacitor.config.ts          # App 配置（appId / 远程地址 / 明文 HTTP / 错误页）
├── android-web/index.html       # 服务器不可达时的本地兜底页
├── scripts/generate-android-assets.mjs   # 用原版 logo 生成图标与启动图（sharp）
└── android/                     # Capacitor 生成的安卓工程（可用 Android Studio 打开）
```

## App 信息

| 项 | 值 |
|---|---|
| 应用名 | TulipAgent |
| 包名 | `com.tulipagent.app` |
| 加载地址 | `http://47.93.205.87/`（见 `frontend/capacitor.config.ts`） |
| 网络 | 允许明文 HTTP（后端与前端暂未配置 SSL） |
| 图标 / 启动图 | 原版 logo（`src/app/icon.png`，脚本会自动清理棋盘格背景与水印） |

## 构建 APK

> 本机已构建产物：`frontend/android/TulipAgent-1.0-debug.apk`（约 5.6MB，debug 签名，可直接安装）。
> 安装方式：把 APK 传到手机后点击安装（需允许「安装未知来源应用」），或连接手机后执行：
> `"%USERPROFILE%\scoop\apps\android-clt\current\platform-tools\adb.exe" install -r frontend\android\TulipAgent-1.0-debug.apk`

### 方式一：GitHub Actions（本机无需安装 Android SDK）

仓库已包含 `.github/workflows/android-build.yml`：

1. 把代码推送到 GitHub（`github` remote）；
2. 打开仓库 **Actions → Build Android APK → Run workflow**；
3. 构建完成后在该次运行页底部下载 `tulipagent-android-debug` 工件（即 `app-debug.apk`），传到手机安装。

> 首次安装需要在手机上允许「安装未知来源应用」。debug 包可以直接分发，不需要签名配置。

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

| 改动 | 是否需要重新发 APK |
|---|---|
| Web 前端（页面、组件、样式） | 否，重新部署前端即可 |
| Capacitor 配置、图标、原生权限 | 是 |
| 服务器地址 | 是 |
