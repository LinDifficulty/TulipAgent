import path from "path";
import type { NextConfig } from "next";

// 开发时通过局域网 IP 打开前端时，Next 默认会拦截跨站请求的 dev 资源，
// 这里放行常见私有网段（192.168 / 10 / 172.16-31）
const privateLanOrigins = [
  "192.168.*.*",
  "10.*.*.*",
  ...Array.from({ length: 16 }, (_, index) => `172.${16 + index}.*.*`),
];

const nextConfig: NextConfig = {
  output: "standalone",
  allowedDevOrigins: privateLanOrigins,
  turbopack: {
    root: path.resolve(__dirname),
  },
};

export default nextConfig;
