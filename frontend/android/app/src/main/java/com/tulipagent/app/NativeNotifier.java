package com.tulipagent.app;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

/**
 * 本地系统通知的统一入口。
 * 通知渠道、小红点与本地哨兵存储（SharedPreferences "tulip_native"）都在这里集中管理。
 */
public final class NativeNotifier {

    public static final String PREFS_NAME = "tulip_native";
    public static final String CHANNEL_ID = "tulip_reminders";
    public static final String EXTRA_LINK = "tulip_link";
    public static final String KEY_PENDING_LINK = "pending_link";

    private NativeNotifier() {
    }

    public static SharedPreferences prefs(Context context) {
        return context.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    public static void ensureChannel(Context context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return;
        }
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager == null || manager.getNotificationChannel(CHANNEL_ID) != null) {
            return;
        }
        NotificationChannel channel = new NotificationChannel(
                CHANNEL_ID, "消息提醒", NotificationManager.IMPORTANCE_HIGH
        );
        channel.setDescription("日程、待办、纪念日、工作任务等提醒");
        channel.enableVibration(true);
        manager.createNotificationChannel(channel);
    }

    public static boolean canPostNotifications(Context context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(
                    context, android.Manifest.permission.POST_NOTIFICATIONS
            ) != PackageManager.PERMISSION_GRANTED) {
                return false;
            }
        }
        return NotificationManagerCompat.from(context).areNotificationsEnabled();
    }

    /**
     * 弹出系统本地通知。
     * updateWatermark=true 时会把已通知水位（last_notified_id）推进到该通知 id，
     * 这样后台广播轮询不会再重复弹出同一条通知。
     */
    public static boolean show(
            Context context, int id, String title, String body,
            String linkJson, boolean updateWatermark
    ) {
        ensureChannel(context);
        if (updateWatermark && id > 0) {
            synchronized (NativeNotifier.class) {
                SharedPreferences prefs = prefs(context);
                long current = prefs.getLong("last_notified_id", 0L);
                if (id > current) {
                    prefs.edit().putLong("last_notified_id", id).apply();
                }
            }
        }
        if (!canPostNotifications(context)) {
            return false;
        }
        try {
            Intent intent = new Intent(context, MainActivity.class);
            intent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            if (linkJson != null && !linkJson.isEmpty()) {
                intent.putExtra(EXTRA_LINK, linkJson);
            }
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                flags |= PendingIntent.FLAG_IMMUTABLE;
            }
            int notificationId = id > 0
                    ? id
                    : (int) (System.currentTimeMillis() % 1000000L) + 100000;
            PendingIntent pendingIntent = PendingIntent.getActivity(
                    context, notificationId, intent, flags
            );
            String safeTitle = (title == null || title.isEmpty()) ? "TulipAgent" : title;
            String safeBody = body == null ? "" : body;
            NotificationCompat.Builder builder = new NotificationCompat.Builder(context, CHANNEL_ID)
                    .setSmallIcon(R.mipmap.ic_launcher)
                    .setContentTitle(safeTitle)
                    .setContentText(safeBody)
                    .setStyle(new NotificationCompat.BigTextStyle().bigText(safeBody))
                    .setAutoCancel(true)
                    .setPriority(NotificationCompat.PRIORITY_HIGH)
                    .setContentIntent(pendingIntent);
            NotificationManagerCompat.from(context).notify(notificationId, builder.build());
            return true;
        } catch (Exception e) {
            return false;
        }
    }
}
