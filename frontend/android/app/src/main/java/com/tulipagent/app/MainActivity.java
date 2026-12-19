package com.tulipagent.app;

import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.webkit.URLUtil;
import android.webkit.WebView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;

import com.getcapacitor.Bridge;
import com.getcapacitor.BridgeActivity;

import org.json.JSONObject;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        // 本地 Capacitor 插件必须在 super.onCreate 之前注册
        registerPlugin(AppUpdaterPlugin.class);
        registerPlugin(LocalNotifyPlugin.class);
        super.onCreate(savedInstanceState);

        setupDownloadListener();
        NativeNotifier.ensureChannel(this);
        handleNotificationIntent(getIntent());

        // 接管系统返回键（含全面屏手势返回）：
        // 1. 先交给 Web（关闭弹窗 / 逐级返回页面）；
        // 2. Web 未处理时走 WebView 历史后退（例如 /admin → 首页）；
        // 3. 都没有时退到后台而不是直接销毁，重新打开可继续之前的页面。
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                handleWebBack();
            }
        });
    }

    /**
     * Android WebView 默认不会处理 <a download> 或 application/octet-stream 下载，
     * 必须由 App 注册 DownloadListener，否则聊天里的文件卡片点了没有任何反应。
     * 文件名优先从 URL 的 name 参数取（前端下载链接会附带），
     * 保证「发票.pdf」保存下来仍然是「发票.pdf」而不是 uuid.bin。
     */
    private void setupDownloadListener() {
        Bridge bridge = getBridge();
        WebView webView = bridge != null ? bridge.getWebView() : null;
        if (webView == null) {
            return;
        }

        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            if (url == null || !(url.startsWith("http://") || url.startsWith("https://"))) {
                return;
            }
            try {
                Uri uri = Uri.parse(url);
                String filename = sanitizeFileName(uri.getQueryParameter("name"));
                if (filename == null || filename.isEmpty()) {
                    filename = URLUtil.guessFileName(url, contentDisposition, mimeType);
                }

                DownloadManager.Request request = new DownloadManager.Request(uri);
                if (mimeType != null && !mimeType.isEmpty()) {
                    request.setMimeType(mimeType);
                }
                if (userAgent != null && !userAgent.isEmpty()) {
                    request.addRequestHeader("User-Agent", userAgent);
                }
                request.setTitle(filename);
                request.setNotificationVisibility(
                        DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED
                );
                try {
                    request.setDestinationInExternalPublicDir(
                            Environment.DIRECTORY_DOWNLOADS,
                            filename
                    );
                } catch (Exception ignored) {
                    // Android 10+ 的分区存储可能不允许直接写公共下载目录，
                    // 此时不指定目标位置，交给系统下载管理器选择默认位置。
                }

                DownloadManager manager = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
                if (manager != null) {
                    manager.enqueue(request);
                    Toast.makeText(this, "开始下载：" + filename, Toast.LENGTH_SHORT).show();
                } else {
                    Toast.makeText(this, "系统下载服务不可用", Toast.LENGTH_SHORT).show();
                }
            } catch (Exception e) {
                Toast.makeText(this, "下载失败，请稍后重试", Toast.LENGTH_SHORT).show();
            }
        });
    }

    /** 只保留安全的文件名，避免 URL 参数造成路径穿越或非法字符 */
    private String sanitizeFileName(String raw) {
        if (raw == null) {
            return null;
        }
        String name = raw.replace("\\", "_").replace("/", "_").replace("\u0000", "");
        name = name.trim();
        if (name.isEmpty() || ".".equals(name) || "..".equals(name)) {
            return null;
        }
        if (name.length() > 120) {
            name = name.substring(0, 120);
        }
        return name;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleNotificationIntent(intent);
    }

    /**
     * 用户点击系统本地通知打开 App 时，通知里可能带有 link（JSON 字符串）。
     * 先写入 SharedPreferences 的 pending_link（冷启动时由网页加载后读取并清空），
     * 同时如果页面已经加载，直接派发 window 事件让前端立刻跳转。
     */
    private void handleNotificationIntent(Intent intent) {
        if (intent == null) {
            return;
        }
        String link = intent.getStringExtra(NativeNotifier.EXTRA_LINK);
        if (link == null || link.isEmpty()) {
            return;
        }
        intent.removeExtra(NativeNotifier.EXTRA_LINK);
        SharedPreferences prefs = NativeNotifier.prefs(this);
        prefs.edit().putString(NativeNotifier.KEY_PENDING_LINK, link).apply();

        Bridge bridge = getBridge();
        WebView webView = bridge != null ? bridge.getWebView() : null;
        if (webView == null) {
            return;
        }
        String js = "(function(){try{window.dispatchEvent(new CustomEvent('tulip:open-notification-link',{detail:"
                + JSONObject.quote(link)
                + "}));}catch(e){}})()";
        webView.evaluateJavascript(js, null);
    }

    private void handleWebBack() {
        Bridge bridge = getBridge();
        WebView webView = bridge != null ? bridge.getWebView() : null;
        if (webView == null) {
            moveTaskToBack(true);
            return;
        }

        webView.evaluateJavascript(
            "(function(){try{return !!(window.__tulipHandleBack && window.__tulipHandleBack());}catch(e){return false;}})()",
            handled -> {
                if ("true".equals(handled)) {
                    return;
                }
                if (webView.canGoBack()) {
                    webView.goBack();
                } else {
                    moveTaskToBack(true);
                }
            }
        );
    }
}
