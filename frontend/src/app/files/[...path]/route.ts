import type { NextRequest } from "next/server";

// 生产环境（Docker + Nginx）前端使用相对路径 /api/，菜品图片地址也是相对路径
// /files/...。如果 Nginx 只把 /api/ 转发给后端，/files/ 会落到 Next.js 上变成
// 404（公网访问时图片显示不出来）。这里把 /files/* 透明转发到 FastAPI。
//
// - Docker Compose 会注入 BACKEND_INTERNAL_URL=http://backend:8000
// - 单机部署默认使用 http://127.0.0.1:8000
// - 若 Nginx 已配置 location /files/ → 后端，请求不会进入 Next.js，互不影响
const BACKEND_INTERNAL_URL = (
  process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

// 只允许普通文件名，避免路径穿越。
// 生成的文件可能带中文名（如「报告_已修改.docx」），因此这里放行 Unicode，
// 但明确拒绝路径分隔符、控制字符和 "."/".."。
const SAFE_SEGMENT = /^[^/\\\x00-\x1f]+$/;

interface RouteContextParams {
  params: Promise<{ path: string[] }>;
}

export async function GET(request: NextRequest, { params }: RouteContextParams) {
  const { path } = await params;
  if (
    !path?.length ||
    path.some(
      (segment) => !SAFE_SEGMENT.test(segment) || segment === "." || segment === ".."
    )
  ) {
    return new Response("Not Found", { status: 404 });
  }

  const encodedPath = path.map((segment) => encodeURIComponent(segment)).join("/");
  // 安装包体积较大，慢速网络下需要更长的传输时间；普通文件仍保持较短超时
  const timeoutMs = path[0] === "releases" ? 120000 : 15000;

  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_INTERNAL_URL}/files/${encodedPath}`, {
      headers: { Accept: request.headers.get("accept") || "*/*" },
      cache: "no-store",
      // 后端卡住时不要让 /files 请求无限期占用连接
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    const timedOut =
      error instanceof Error &&
      (error.name === "TimeoutError" || error.name === "AbortError");
    return new Response(timedOut ? "Gateway Timeout" : "Bad Gateway", {
      status: timedOut ? 504 : 502,
    });
  }

  if (!upstream.ok || !upstream.body) {
    return new Response("Not Found", {
      status: upstream.status === 404 ? 404 : 502,
    });
  }

  const headers = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const contentLength = upstream.headers.get("content-length");
  if (contentLength) headers.set("Content-Length", contentLength);
  // 上传文件名是 uuid，内容不会变化，可以长期缓存
  headers.set("Cache-Control", "public, max-age=31536000, immutable");

  return new Response(upstream.body, { status: 200, headers });
}
