package com.tulipagent.app;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * 后台通知轮询 + 离线快照刷新。
 *
 * 没有 FCM / 厂商推送通道（自用 + 明文 HTTP），改为由 AlarmManager 每 15 分钟
 * 唤醒 NotificationPollReceiver 拉取未读通知，有新的就弹系统本地通知，
 * 顺便把 /api/offline/snapshot 存到本地供断网时的兜底页查看。
 */
public final class NotificationPoller {

    public static final long INTERVAL_MS = 15 * 60 * 1000L;
    private static final int ALARM_REQUEST_CODE = 1001;
    private static final int MAX_POSTS_PER_POLL = 3;

    private NotificationPoller() {
    }

    public static void scheduleAlarm(Context context) {
        try {
            AlarmManager manager = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
            if (manager == null) {
                return;
            }
            PendingIntent intent = buildAlarmIntent(context);
            long triggerAt = System.currentTimeMillis() + 60 * 1000L;
            manager.setInexactRepeating(
                    AlarmManager.RTC_WAKEUP, triggerAt, INTERVAL_MS, intent
            );
        } catch (Exception ignored) {
        }
    }

    public static void cancelAlarm(Context context) {
        try {
            AlarmManager manager = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
            if (manager == null) {
                return;
            }
            manager.cancel(buildAlarmIntent(context));
        } catch (Exception ignored) {
        }
    }

    private static PendingIntent buildAlarmIntent(Context context) {
        Intent intent = new Intent(context, NotificationPollReceiver.class);
        intent.setAction(NotificationPollReceiver.ACTION_POLL);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            flags |= PendingIntent.FLAG_IMMUTABLE;
        }
        return PendingIntent.getBroadcast(context, ALARM_REQUEST_CODE, intent, flags);
    }

    private static String httpGet(String urlString, String token) throws Exception {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(urlString);
            conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(15000);
            conn.setRequestMethod("GET");
            conn.setRequestProperty("Authorization", "Bearer " + token);
            conn.setRequestProperty("Accept", "application/json");
            int code = conn.getResponseCode();
            if (code != HttpURLConnection.HTTP_OK) {
                return null;
            }
            try (InputStream in = conn.getInputStream();
                 BufferedReader reader = new BufferedReader(
                         new InputStreamReader(in, StandardCharsets.UTF_8))) {
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) {
                    sb.append(line);
                }
                return sb.toString();
            }
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    /** 拉取一次未读通知（弹出新的本地通知）并刷新离线快照；任何失败都静默忽略 */
    public static void pollOnce(Context context) {
        Context appContext = context.getApplicationContext();
        SharedPreferences prefs = NativeNotifier.prefs(appContext);
        String token = prefs.getString("token", "");
        String apiBase = prefs.getString("api_base", "");
        if (token == null || token.isEmpty() || apiBase == null || apiBase.isEmpty()) {
            return;
        }
        String base = apiBase.endsWith("/")
                ? apiBase.substring(0, apiBase.length() - 1)
                : apiBase;

        // 1) 未读通知
        try {
            String body = httpGet(base + "/api/notifications/?unread_only=true&limit=10", token);
            if (body != null) {
                JSONArray items = new JSONArray(body);
                long lastId = prefs.getLong("last_notified_id", 0L);
                long maxSeen = lastId;
                List<JSONObject> fresh = new ArrayList<>();
                for (int i = 0; i < items.length(); i++) {
                    JSONObject item = items.optJSONObject(i);
                    if (item == null) {
                        continue;
                    }
                    long id = item.optLong("id", 0L);
                    if (id > maxSeen) {
                        maxSeen = id;
                    }
                    if (id > lastId && !item.optBoolean("read", false)) {
                        fresh.add(item);
                    }
                }
                Collections.sort(fresh, (a, b) -> Long.compare(
                        a.optLong("id", 0L), b.optLong("id", 0L)
                ));
                int posted = 0;
                for (JSONObject item : fresh) {
                    if (posted >= MAX_POSTS_PER_POLL) {
                        break;
                    }
                    int id = (int) item.optLong("id", 0L);
                    String title = item.optString("title", "TulipAgent");
                    String text = item.optString("body", "");
                    Object linkObj = item.opt("link");
                    String linkJson = "";
                    if (linkObj instanceof JSONObject) {
                        linkJson = linkObj.toString();
                    } else if (linkObj instanceof String) {
                        linkJson = (String) linkObj;
                    }
                    NativeNotifier.show(appContext, id, title, text, linkJson, false);
                    posted++;
                }
                if (maxSeen > lastId) {
                    prefs.edit().putLong("last_notified_id", maxSeen).apply();
                }
            }
        } catch (Throwable ignored) {
        }

        // 2) 离线快照（断网兜底页读取）
        try {
            String snapshot = httpGet(base + "/api/offline/snapshot", token);
            if (snapshot != null && !snapshot.isEmpty()) {
                prefs.edit()
                        .putString("offline_snapshot", snapshot)
                        .putLong("offline_saved_at", System.currentTimeMillis())
                        .apply();
            }
        } catch (Throwable ignored) {
        }
    }
}
