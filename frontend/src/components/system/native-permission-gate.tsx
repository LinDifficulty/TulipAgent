"use client";

import { useEffect } from "react";
import {
  getNativePlatform,
  requestNativeNotificationPermission,
} from "@/lib/native-bridge";

/** 是否已经自动申请过通知权限（按 App 安装周期保存在 WebView localStorage） */
const NOTIFICATION_ASKED_KEY = "tulip_notification_permission_asked";

/**
 * 原生壳启动权限申请（挂在根布局）：
 * - Android 13+ 的 POST_NOTIFICATIONS 是运行时权限，App 不主动申请时系统不会弹窗，
 *   本地通知与后台提醒都会静默失效。安装后首次启动主动申请一次；
 * - 用户拒绝后打开通知中心点击铃铛仍会再次申请（见 notification-bell.tsx）；
 * - HarmonyOS 的通知权限由通知中心触发，麦克风权限在 HAP 原生侧启动时申请，这里不处理。
 */
export function NativePermissionGate() {
  useEffect(() => {
    let cancelled = false;

    const run = async () => {
      try {
        const platform = await getNativePlatform();
        if (cancelled || platform !== "android") return;
        let asked = false;
        try {
          asked = localStorage.getItem(NOTIFICATION_ASKED_KEY) === "1";
        } catch {
          // 忽略 localStorage 不可用
        }
        if (asked) return;
        await requestNativeNotificationPermission();
        if (cancelled) return;
        try {
          localStorage.setItem(NOTIFICATION_ASKED_KEY, "1");
        } catch {
          // 忽略
        }
      } catch {
        // 忽略（普通浏览器中不会走到这里）
      }
    };

    void run();
    return () => {
      cancelled = true;
    };
  }, []);

  return null;
}
