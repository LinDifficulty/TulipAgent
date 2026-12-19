package com.tulipagent.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

/**
 * AlarmManager 定时唤醒入口：每 15 分钟轮询一次未读通知并刷新离线快照；
 * 开机后若开启了后台同步则重新安排闹钟。
 */
public class NotificationPollReceiver extends BroadcastReceiver {

    public static final String ACTION_POLL = "com.tulipagent.app.action.POLL_NOTIFICATIONS";

    @Override
    public void onReceive(Context context, Intent intent) {
        final Context appContext = context.getApplicationContext();
        final PendingResult pendingResult = goAsync();
        final String action = intent != null ? intent.getAction() : null;
        new Thread(() -> {
            try {
                if (Intent.ACTION_BOOT_COMPLETED.equals(action)) {
                    SharedPreferences prefs = NativeNotifier.prefs(appContext);
                    if (prefs.getBoolean("bg_enabled", false)) {
                        NotificationPoller.scheduleAlarm(appContext);
                    }
                } else {
                    NotificationPoller.pollOnce(appContext);
                }
            } catch (Throwable ignored) {
            } finally {
                try {
                    pendingResult.finish();
                } catch (Throwable ignored) {
                }
            }
        }, "tulip-notification-poll").start();
    }
}
