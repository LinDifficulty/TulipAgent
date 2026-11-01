"use client";

import { useEffect } from "react";
import { installBackBridge } from "@/lib/back-navigation";

/** 把 Web 侧的返回处理入口暴露给安卓原生壳（MainActivity） */
export function BackBridge() {
  useEffect(() => installBackBridge(), []);
  return null;
}
