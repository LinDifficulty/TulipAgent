package com.tulipagent.app;

import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;

import androidx.core.content.FileProvider;
import androidx.core.content.pm.PackageInfoCompat;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 应用内自更新插件。
 *
 * 流程：JS 调用 downloadAndInstall({url, sha256}) → 原生下载 APK 到应用私有缓存
 * → 校验 SHA-256、包名与 versionCode → 通过 FileProvider 调起系统安装器。
 * 下载过程中通过 downloadProgress 事件回传进度。
 */
@CapacitorPlugin(name = "AppUpdater")
public class AppUpdaterPlugin extends Plugin {

    private final ExecutorService executor = Executors.newSingleThreadExecutor();

    @Override
    protected void handleOnDestroy() {
        executor.shutdownNow();
        super.handleOnDestroy();
    }

    /** 返回当前安装包版本信息 */
    @PluginMethod
    public void getInfo(PluginCall call) {
        try {
            Context context = getContext();
            PackageManager pm = context.getPackageManager();
            PackageInfo info = pm.getPackageInfo(context.getPackageName(), 0);
            JSObject ret = new JSObject();
            ret.put("versionCode", PackageInfoCompat.getLongVersionCode(info));
            ret.put("versionName", info.versionName);
            ret.put("packageName", context.getPackageName());
            ret.put("platform", "android");
            ret.put("canInstall", canInstallPackages());
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("读取版本信息失败: " + e.getMessage(), e);
        }
    }

    /** 打开系统「允许安装未知应用」设置页 */
    @PluginMethod
    public void openInstallPermissionSettings(PluginCall call) {
        openInstallPermissionSettingsInternal();
        call.resolve();
    }

    /**
     * 下载并调起安装。
     * 入参：url（必填）、sha256（可选但强烈建议）、versionCode（可选，仅用于日志）
     * 返回：{ status: "installing" | "permission_required" }
     */
    @PluginMethod
    public void downloadAndInstall(PluginCall call) {
        String url = call.getString("url");
        if (url == null || url.trim().isEmpty()) {
            call.reject("缺少安装包下载地址");
            return;
        }
        String expectedSha256 = call.getString("sha256");
        final String downloadUrl = url.trim();
        final String sha256 = expectedSha256 == null ? "" : expectedSha256.trim();

        // 首次更新需要用户允许「安装未知应用」，先跳到系统设置页
        if (!canInstallPackages()) {
            openInstallPermissionSettingsInternal();
            JSObject ret = new JSObject();
            ret.put("status", "permission_required");
            call.resolve(ret);
            return;
        }

        executor.execute(() -> {
            try {
                Context context = getContext();
                File updatesDir = new File(context.getCacheDir(), "updates");
                if (!updatesDir.exists() && !updatesDir.mkdirs()) {
                    throw new IOException("无法创建更新目录");
                }
                File apkFile = new File(updatesDir, "tulipagent-update.apk");
                if (apkFile.exists() && !apkFile.delete()) {
                    throw new IOException("无法清理旧的安装包");
                }

                downloadApk(downloadUrl, apkFile);

                if (!sha256.isEmpty()) {
                    String actualSha256 = sha256(apkFile);
                    if (!actualSha256.equalsIgnoreCase(sha256)) {
                        //noinspection ResultOfMethodCallIgnored
                        apkFile.delete();
                        throw new IOException("安装包校验失败（SHA-256 不匹配）");
                    }
                }

                verifyApkFile(apkFile);

                // 下载期间用户可能切换了权限，再检查一次
                if (!canInstallPackages()) {
                    openInstallPermissionSettingsInternal();
                    JSObject ret = new JSObject();
                    ret.put("status", "permission_required");
                    call.resolve(ret);
                    return;
                }

                getBridge().executeOnMainThread(() -> {
                    try {
                        launchInstaller(apkFile);
                        JSObject ret = new JSObject();
                        ret.put("status", "installing");
                        call.resolve(ret);
                    } catch (Exception e) {
                        call.reject("无法调起系统安装程序: " + e.getMessage(), e);
                    }
                });
            } catch (Exception e) {
                String message = e.getMessage() != null ? e.getMessage() : "更新失败";
                getBridge().executeOnMainThread(() -> call.reject(message, e));
            }
        });
    }

    private boolean canInstallPackages() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            return getContext().getPackageManager().canRequestPackageInstalls();
        }
        return true;
    }

    private void openInstallPermissionSettingsInternal() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return;
        }
        getBridge().executeOnMainThread(() -> {
            try {
                Context context = getContext();
                Intent intent = new Intent(
                        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + context.getPackageName())
                );
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                context.startActivity(intent);
            } catch (Exception ignored) {
                // 部分定制系统没有该设置页，忽略即可，后续安装时系统仍会提示
            }
        });
    }

    private void downloadApk(String urlString, File target) throws IOException {
        String currentUrl = urlString;
        for (int redirect = 0; redirect < 4; redirect++) {
            HttpURLConnection conn = null;
            try {
                URL url = new URL(currentUrl);
                conn = (HttpURLConnection) url.openConnection();
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(30000);
                conn.setInstanceFollowRedirects(false);
                conn.connect();

                int code = conn.getResponseCode();
                if (code == HttpURLConnection.HTTP_MOVED_PERM
                        || code == HttpURLConnection.HTTP_MOVED_TEMP
                        || code == HttpURLConnection.HTTP_SEE_OTHER
                        || code == 307
                        || code == 308) {
                    String location = conn.getHeaderField("Location");
                    if (location == null || location.isEmpty()) {
                        throw new IOException("下载地址重定向异常");
                    }
                    currentUrl = new URL(url, location).toString();
                    continue;
                }
                if (code != HttpURLConnection.HTTP_OK) {
                    throw new IOException("下载失败（HTTP " + code + "）");
                }

                long total = conn.getContentLengthLong();
                try (InputStream in = new BufferedInputStream(conn.getInputStream());
                     OutputStream out = new FileOutputStream(target)) {
                    byte[] buffer = new byte[16 * 1024];
                    long downloaded = 0;
                    int lastPercent = -1;
                    long lastNotifyAt = 0;
                    int read;
                    while ((read = in.read(buffer)) != -1) {
                        out.write(buffer, 0, read);
                        downloaded += read;
                        long now = System.currentTimeMillis();
                        if (total > 0) {
                            int percent = (int) Math.min(100, downloaded * 100 / total);
                            if (percent != lastPercent && (percent == 100 || now - lastNotifyAt >= 100)) {
                                lastPercent = percent;
                                lastNotifyAt = now;
                                emitProgress(percent, downloaded, total);
                            }
                        }
                    }
                }
                return;
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }
        throw new IOException("下载地址重定向次数过多");
    }

    private void emitProgress(int percent, long downloaded, long total) {
        JSObject data = new JSObject();
        data.put("percent", percent);
        data.put("downloaded", downloaded);
        data.put("total", total);
        getBridge().executeOnMainThread(() -> notifyListeners("downloadProgress", data));
    }

    private String sha256(File file) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (InputStream in = new FileInputStream(file)) {
            byte[] buffer = new byte[16 * 1024];
            int read;
            while ((read = in.read(buffer)) != -1) {
                digest.update(buffer, 0, read);
            }
        }
        StringBuilder sb = new StringBuilder();
        for (byte b : digest.digest()) {
            sb.append(String.format(Locale.US, "%02x", b));
        }
        return sb.toString();
    }

    /** 校验下载到的文件确实是一个更高版本的本应用 APK */
    private void verifyApkFile(File apkFile) throws Exception {
        Context context = getContext();
        PackageManager pm = context.getPackageManager();
        PackageInfo archive = getArchiveInfo(pm, apkFile.getAbsolutePath());
        if (archive == null) {
            throw new IOException("安装包无效或已损坏");
        }
        if (!context.getPackageName().equals(archive.packageName)) {
            throw new IOException("安装包包名不匹配");
        }
        PackageInfo current = pm.getPackageInfo(context.getPackageName(), 0);
        if (PackageInfoCompat.getLongVersionCode(archive) <= PackageInfoCompat.getLongVersionCode(current)) {
            throw new IOException("安装包版本不高于当前版本");
        }
    }

    private PackageInfo getArchiveInfo(PackageManager pm, String apkPath) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return pm.getPackageArchiveInfo(apkPath, PackageManager.PackageInfoFlags.of(0));
        }
        //noinspection deprecation
        return pm.getPackageArchiveInfo(apkPath, 0);
    }

    private void launchInstaller(File apkFile) {
        Context context = getContext();
        Uri uri = FileProvider.getUriForFile(
                context,
                context.getPackageName() + ".fileprovider",
                apkFile
        );
        Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(uri, "application/vnd.android.package-archive");
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        context.startActivity(intent);
    }
}
