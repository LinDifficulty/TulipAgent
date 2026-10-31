// 后端地址解析：优先使用显式配置（生产同源时为空字符串）；
// 未配置时按当前页面主机名推导，这样手机/平板通过局域网 IP 打开前端时，
// 会自动请求同一台机器上的 8000 端口，而不是设备自己的 localhost。
export function resolveApiBase(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL;
  if (configured !== undefined) return configured;
  if (typeof window !== "undefined") {
    return `${window.location.protocol}//${window.location.hostname}:8000`;
  }
  return "http://localhost:8000";
}

export const API_BASE = resolveApiBase();
