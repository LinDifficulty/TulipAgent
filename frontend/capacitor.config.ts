import type { CapacitorConfig } from "@capacitor/cli";

/**
 * Android 壳工程配置（不影响 Web 端的构建与部署）。
 *
 * 采用「远程加载」模式：WebView 直接打开公网部署的前端，
 * 因此前端改动无需重新打包 APK，装一次即随 Web 一起更新。
 *
 * 未来换成域名 + HTTPS 后，只需修改 server.url 并重新构建 APK。
 */
const config: CapacitorConfig = {
  appId: "com.tulipagent.app",
  appName: "TulipAgent",
  // 服务器不可达时的本地兜底页所在目录（远程加载模式下仅用于 errorPath）
  webDir: "android-web",
  server: {
    url: "http://47.93.205.87/",
    // 暂未配置 SSL，需允许明文 HTTP
    cleartext: true,
    // 连不上服务器时展示本地错误页
    errorPath: "index.html",
  },
};

export default config;
