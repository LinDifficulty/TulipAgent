package com.tulipagent.app;

import android.Manifest;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.util.Base64;

import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;

/**
 * 本地通知 / 离线快照 / 原生录音插件（对应前端 lib/native-bridge.ts）。
 *
 * - showNotification / requestPermission / getStatus：系统本地通知
 * - configureBackground / stopBackground / syncNow：AlarmManager 后台轮询通知
 * - saveOfflineSnapshot / getOfflineSnapshot：断网兜底页使用的离线快照
 * - consumePendingLink：取出系统通知点击带来的跳转链接
 * - startVoiceCapture / stopVoiceCapture / cancelVoiceCapture：AudioRecord 录音（WAV）
 * - startVoiceStream / pullVoiceChunk / stopVoiceStream：流式 PCM 采集（电话模式）
 */
@CapacitorPlugin(
        name = "LocalNotify",
        permissions = {
                @Permission(alias = "notifications", strings = {Manifest.permission.POST_NOTIFICATIONS}),
                @Permission(alias = "microphone", strings = {Manifest.permission.RECORD_AUDIO})
        }
)
public class LocalNotifyPlugin extends Plugin {

    private final VoiceCapture voiceCapture = new VoiceCapture();
    /** 当前等待权限回调的请求是否为流式采集（电话模式） */
    private volatile boolean streamRequestPending = false;

    @Override
    public void load() {
        NativeNotifier.ensureChannel(getContext());
    }

    @PluginMethod
    public void getStatus(PluginCall call) {
        JSObject ret = new JSObject();
        ret.put("available", true);
        ret.put("notificationsEnabled", NativeNotifier.canPostNotifications(getContext()));
        call.resolve(ret);
    }

    @PluginMethod
    public void requestPermission(PluginCall call) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && getPermissionState("notifications") != PermissionState.GRANTED) {
            requestPermissionForAlias("notifications", call, "notificationPermissionCallback");
            return;
        }
        resolvePermission(call);
    }

    @PermissionCallback
    private void notificationPermissionCallback(PluginCall call) {
        resolvePermission(call);
    }

    private void resolvePermission(PluginCall call) {
        JSObject ret = new JSObject();
        ret.put("granted", NativeNotifier.canPostNotifications(getContext()));
        call.resolve(ret);
    }

    @PluginMethod
    public void showNotification(PluginCall call) {
        String title = call.getString("title", "TulipAgent");
        String body = call.getString("body", "");
        String link = call.getString("link", "");
        Integer id = call.getInt("id");
        boolean shown = NativeNotifier.show(
                getContext(), id != null ? id : 0, title, body, link, true
        );
        JSObject ret = new JSObject();
        ret.put("shown", shown);
        call.resolve(ret);
    }

    @PluginMethod
    public void configureBackground(PluginCall call) {
        String apiBase = call.getString("apiBase", "");
        String token = call.getString("token", "");
        Context context = getContext();
        SharedPreferences prefs = NativeNotifier.prefs(context);
        prefs.edit()
                .putString("api_base", apiBase == null ? "" : apiBase)
                .putString("token", token == null ? "" : token)
                .putBoolean("bg_enabled", true)
                .commit();
        NotificationPoller.scheduleAlarm(context);
        call.resolve();
        // 立即同步一次（通知 + 离线快照）
        new Thread(() -> {
            try {
                NotificationPoller.pollOnce(context);
            } catch (Throwable ignored) {
            }
        }, "tulip-notification-sync").start();
    }

    @PluginMethod
    public void stopBackground(PluginCall call) {
        Context context = getContext();
        NativeNotifier.prefs(context).edit().putBoolean("bg_enabled", false).apply();
        NotificationPoller.cancelAlarm(context);
        call.resolve();
    }

    @PluginMethod
    public void syncNow(PluginCall call) {
        Context context = getContext();
        new Thread(() -> {
            try {
                NotificationPoller.pollOnce(context);
            } catch (Throwable ignored) {
            }
            getBridge().executeOnMainThread(call::resolve);
        }, "tulip-notification-sync").start();
    }

    @PluginMethod
    public void saveOfflineSnapshot(PluginCall call) {
        String snapshot = call.getString("snapshot", "");
        NativeNotifier.prefs(getContext()).edit()
                .putString("offline_snapshot", snapshot == null ? "" : snapshot)
                .putLong("offline_saved_at", System.currentTimeMillis())
                .apply();
        call.resolve();
    }

    @PluginMethod
    public void getOfflineSnapshot(PluginCall call) {
        SharedPreferences prefs = NativeNotifier.prefs(getContext());
        JSObject ret = new JSObject();
        ret.put("snapshot", prefs.getString("offline_snapshot", null));
        ret.put("savedAt", prefs.getLong("offline_saved_at", 0L));
        call.resolve(ret);
    }

    @PluginMethod
    public void clearLocalData(PluginCall call) {
        Context context = getContext();
        NotificationPoller.cancelAlarm(context);
        NativeNotifier.prefs(context).edit()
                .remove("token")
                .remove("api_base")
                .remove("offline_snapshot")
                .remove("offline_saved_at")
                .remove("last_notified_id")
                .remove("bg_enabled")
                .remove(NativeNotifier.KEY_PENDING_LINK)
                .apply();
        voiceCapture.cancel();
        call.resolve();
    }

    /** 取出（并清空）系统通知点击后待处理的跳转链接（冷启动场景） */
    @PluginMethod
    public void consumePendingLink(PluginCall call) {
        SharedPreferences prefs = NativeNotifier.prefs(getContext());
        String link = prefs.getString(NativeNotifier.KEY_PENDING_LINK, null);
        if (link != null) {
            prefs.edit().remove(NativeNotifier.KEY_PENDING_LINK).apply();
        }
        JSObject ret = new JSObject();
        ret.put("link", link);
        call.resolve(ret);
    }

    // ===== 原生录音（HTTP 页面没有 getUserMedia 时的兜底） =====

    @PluginMethod
    public void startVoiceCapture(PluginCall call) {
        streamRequestPending = false;
        if (getPermissionState("microphone") != PermissionState.GRANTED) {
            requestPermissionForAlias("microphone", call, "micPermissionCallback");
            return;
        }
        startCaptureInternal(call);
    }

    @PermissionCallback
    private void micPermissionCallback(PluginCall call) {
        boolean isStream = streamRequestPending;
        streamRequestPending = false;
        if (getPermissionState("microphone") == PermissionState.GRANTED) {
            if (isStream) {
                startStreamInternal(call);
            } else {
                startCaptureInternal(call);
            }
        } else {
            call.reject("没有麦克风权限，请在系统设置中允许使用麦克风");
        }
    }

    private void startCaptureInternal(PluginCall call) {
        try {
            voiceCapture.start();
            JSObject ret = new JSObject();
            ret.put("started", true);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject(e.getMessage() != null ? e.getMessage() : "无法开始录音", e);
        }
    }

    // ===== 电话模式：流式 PCM 采集（前端轮询取增量做本地断句） =====

    @PluginMethod
    public void startVoiceStream(PluginCall call) {
        if (getPermissionState("microphone") != PermissionState.GRANTED) {
            streamRequestPending = true;
            requestPermissionForAlias("microphone", call, "micPermissionCallback");
            return;
        }
        startStreamInternal(call);
    }

    private void startStreamInternal(PluginCall call) {
        try {
            voiceCapture.start();
            JSObject ret = new JSObject();
            ret.put("started", true);
            ret.put("sampleRate", VoiceCapture.SAMPLE_RATE);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject(e.getMessage() != null ? e.getMessage() : "无法开始录音", e);
        }
    }

    @PluginMethod
    public void pullVoiceChunk(PluginCall call) {
        byte[] pcm = voiceCapture.drainPcm();
        JSObject ret = new JSObject();
        ret.put("pcmBase64", pcm.length > 0 ? Base64.encodeToString(pcm, Base64.NO_WRAP) : "");
        ret.put("active", voiceCapture.isCapturing());
        String error = voiceCapture.getError();
        if (error != null) {
            ret.put("error", error);
        }
        call.resolve(ret);
    }

    @PluginMethod
    public void stopVoiceStream(PluginCall call) {
        byte[] pcm = voiceCapture.stopStream();
        JSObject ret = new JSObject();
        ret.put("pcmBase64", pcm.length > 0 ? Base64.encodeToString(pcm, Base64.NO_WRAP) : "");
        call.resolve(ret);
    }

    @PluginMethod
    public void stopVoiceCapture(PluginCall call) {
        try {
            byte[] wav = voiceCapture.stopAsWav();
            if (wav == null || wav.length <= 44) {
                call.reject("没有录到声音，请靠近麦克风再试一次");
                return;
            }
            JSObject ret = new JSObject();
            ret.put("wavBase64", Base64.encodeToString(wav, Base64.NO_WRAP));
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("录音失败，请重试", e);
        }
    }

    @PluginMethod
    public void cancelVoiceCapture(PluginCall call) {
        voiceCapture.cancel();
        call.resolve();
    }

    @Override
    protected void handleOnDestroy() {
        voiceCapture.cancel();
        super.handleOnDestroy();
    }
}
