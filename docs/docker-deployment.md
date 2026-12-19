# TulipAgent Docker 部署指南

## 目录

- [前置要求](#前置要求)
- [快速启动](#快速启动)
- [环境变量配置](#环境变量配置)
- [常用管理命令](#常用管理命令)
- [数据持久化](#数据持久化)
- [Nginx 反向代理（可选）](#nginx-反向代理可选)
- [常见问题](#常见问题)

## 前置要求

| 软件 | 最低版本 | 说明 |
|------|---------|------|
| Docker | 20.10+ | [安装文档](https://docs.docker.com/engine/install/) |
| Docker Compose | 2.0+（推荐）或 1.29+ | 随 Docker Desktop 自带；Linux 下可能需要单独安装 |

验证安装：

```bash
docker --version
docker compose version
```

## 快速启动

### 1. 创建环境变量文件

从生产环境模板复制一份，填入你的实际配置：

```bash
cp .env.production.example .env
```

编辑 `.env` 文件，至少需要配置 **LLM 提供商** 的 API Key。详见 [环境变量配置](#环境变量配置)。

### 2. 一键部署

```bash
bash deploy.sh
```

脚本会依次完成：拉取最新代码 → 判断哪些服务需要重建 → 构建并启动 → 清理旧镜像。

- **首次运行**会构建前后端镜像并下载依赖（约 2-5 分钟，取决于网络）。
- **后续更新**同样只执行 `bash deploy.sh`，脚本会根据上次部署的 commit 自动判断只重建改动过的服务，依赖层和 npm 缓存都会被复用，不会重新下载全部依赖。

> 也可以不用脚本，手动执行 `docker compose up -d`。

### 3. 验证服务

```bash
# 查看容器运行状态
docker compose ps

# 检查后端健康
curl http://localhost:8000/health

# 在浏览器中打开前端
# http://localhost:3000
```

两个容器都显示 `Up` (healthy) 即为启动成功。

## 环境变量配置

`.env` 文件中的所有配置项：

### LLM 配置（必填）

项目支持三种 LLM 提供商，选择一种即可：

**方式一：DeepSeek（推荐，国内网络友好）**

```bash
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

**联网搜索**：`web_tool` 使用 DeepSeek 官方 Search / Fetch API（与 `DEEPSEEK_API_KEY` 共用同一个 Key），默认开启；不需要时设置 `WEB_SEARCH_ENABLED=false`。若 `DEEPSEEK_BASE_URL` 是未实现 `/v1/tools/*` 的第三方代理，可用 `DEEPSEEK_SEARCH_BASE_URL=https://api.deepseek.com` 单独指定搜索地址。

**语音（录音转文字 / 回复播报）**：同样使用 DeepSeek 的 `/v1/tools/asr` 与 `/v1/tools/tts`，与 `DEEPSEEK_API_KEY` 共用同一个 Key，默认开启；不需要时设置 `VOICE_ENABLED=false`（前端会隐藏麦克风和播报按钮）。若代理地址不支持 `/v1/tools/*`，用 `DEEPSEEK_VOICE_BASE_URL=https://api.deepseek.com` 单独指定。其他可选项：`DEEPSEEK_TTS_VOICE=stella`（或 `tide`）、`VOICE_TTS_MAX_CHARS=1000`、`VOICE_TIMEOUT=60`。

**站内消息通知**：后端进程内的调度器（APScheduler）每 `NOTIFICATION_SCAN_INTERVAL_SECONDS` 秒（默认 60）扫描一次日程提醒、待办到期、纪念日（提前 3 天 / 1 天 / 当天）和工作任务到期，并按共享范围为相关成员写入站内通知；网页端轮询未读通知，移动端通过系统本地通知提醒。无需额外配置。

**方式二：OpenAI（或兼容 API）**

```bash
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
OPENAI_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
```

**方式三：Ollama（本地模型，无需联网）**

```bash
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=qwen2.5:7b
```

> **Ollama 注意**：容器内无法直接访问宿主机的 `localhost`，需要使用 `host.docker.internal`（Windows/Mac）或在 Linux 下使用宿主机实际 IP。

### LLM 通用配置

```bash
LLM_TEMPERATURE=0.7       # 生成温度 0-2，越高越随机
LLM_MAX_TOKENS=2000       # 单次回复最大 token 数
```

### 数据库与存储

默认路径已经指向 `/app/data/` 下的子目录（容器内），通过 volume 映射到宿主机 `./data/`：

```bash
DATABASE_URL=sqlite+aiosqlite:///./data/sqlite/tulipagent.db
CHROMA_PERSIST_DIR=./data/chroma
FILES_DIR=./data/files
```

一般不需要修改。

### 其他可选配置

```bash
DEBUG=false                        # 生产环境务必设为 false
CORS_ORIGINS=http://example.com    # 仅在直接暴露后端端口时需要
NEXT_PUBLIC_API_URL=              # 留空：前端用相对路径 /api/；填写完整地址：直接请求后端
```

### 快递100 物流查询（已停用）

快递追踪功能已停用（后端路由与调度任务均已注释，前端工作台不再显示入口），
`KUAIDI100_CUSTOMER` / `KUAIDI100_KEY` 配置仅为日后恢复保留，无需填写。

## 常用管理命令

### 启动 / 停止 / 重启

```bash
# 启动（后台运行）
docker compose up -d

# 查看日志
docker compose logs -f              # 跟踪所有服务
docker compose logs -f backend      # 只看后端
docker compose logs -f frontend     # 只看前端

# 停止
docker compose stop

# 重启
docker compose restart

# 停止并删除容器（数据卷不受影响）
docker compose down
```

### 增量部署（日常更新）

日常更新只需一条命令：

```bash
bash deploy.sh
```

脚本会记录上次部署的 commit，对比本次改动的文件，只重建受影响的服务
（改后端不会重跑前端 `next build`，改前端不会重装 Python 依赖），然后清理旧镜像。

可选参数：

```bash
bash deploy.sh backend    # 强制只重建后端
bash deploy.sh frontend   # 强制只重建前端
bash deploy.sh --all      # 强制重建前后端
bash deploy.sh --no-pull  # 代码已手动更新时，跳过 git pull
```

底层缓存机制：

- **后端**：依赖安装层只依赖 `pyproject.toml`。只要 dependencies 不变，改 Python 代码不会触发依赖重装（通常只耗时几秒）。
- **前端**：`package.json` / `package-lock.json` 不变时，直接复用 npm 缓存和 `node_modules` 层，只重跑 `next build`。
- **下载缓存**：pip / npm 的下载缓存通过 BuildKit cache mount 保存在构建机上，不会写进镜像。

也可以不用脚本，手动只重建改动的一方：

```bash
docker compose up -d --build backend
docker compose up -d --build frontend
```

> 第一次构建或依赖文件变化时仍会下载一次依赖，之后重建都会命中缓存。
> 缓存挂载需要 BuildKit（Docker Compose v2 默认开启）。
>
> 修改 `.env` 后同样执行 `bash deploy.sh`（无需重建镜像）。如果容器没有应用新配置，
> 可手动执行 `docker compose up -d --force-recreate`。

### 清理构建缓存与旧镜像

```bash
# 查看空间占用
docker system df

# 清理旧的悬空镜像
docker image prune -f

# 需要释放更多空间时才清理构建缓存
# （清理后下一次构建会重新下载依赖，谨慎执行）
docker builder prune -f
```

### 容器状态检查

```bash
# 查看运行状态（绿色 healthy 表示正常）
docker compose ps

# 查看资源占用
docker stats tulipagent-backend tulipagent-frontend

# 进入后端容器执行命令
docker exec -it tulipagent-backend bash

# 进入前端容器
docker exec -it tulipagent-frontend sh
```

## 架构说明

```
                    ┌──────────────────────────────┐
                    │     Docker Bridge Network     │
                    │     tulipagent-network        │
                    │                               │
   Port 8000 ──────┤  ┌─────────────────────────┐  │
                    │  │   tulipagent-backend    │  │
                    │  │   FastAPI + Uvicorn     │  │
                    │  │   Port: 8000            │  │
                    │  │   /health → 健康检查    │  │
                    │  └───────────┬─────────────┘  │
                    │              │                 │
   Port 3000 ──────┤  ┌───────────▼─────────────┐  │
                    │  │   tulipagent-frontend   │  │
                    │  │   Next.js standalone    │  │
                    │  │   Port: 3000            │  │
                    │  │   /api/* → 透传后端     │  │
                    │  └─────────────────────────┘  │
                    └──────────────────────────────┘

   Host 文件系统：
   ./data/  ───────> /app/data/  （SQLite + ChromaDB + 上传文件）
```

- **前端**通过相对路径 `/api/*` 请求后端，浏览器同源，不触发 CORS
- **后端**提供 `/health` 端点，Compose 以此判断 `service_healthy`
- **数据**通过 bind mount 映射到宿主机 `./data/` 目录，删除容器不会丢失数据

## 数据持久化

### 数据目录结构

```
data/
├── sqlite/
│   └── tulipagent.db      # SQLite 主数据库（用户、事件、待办等）
├── chroma/                 # ChromaDB 向量存储（AI 对话记忆）
└── files/                  # 用户上传文件（菜品图片、聊天附件等）
```

### 备份数据

```bash
# 备份整个 data 目录
tar -czf tulipagent-data-$(date +%Y%m%d).tar.gz data/

# 备份到远程服务器
scp tulipagent-data-*.tar.gz user@remote:/backup/
```

### 恢复数据

```bash
# 停止服务
docker compose down

# 恢复数据目录
tar -xzf tulipagent-data-20260701.tar.gz

# 重新启动
docker compose up -d
```

> 建议设置定时任务（crontab）每天备份一次 `data/` 目录。

## Nginx 反向代理（可选）

如果需要在同一台服务器上运行多个服务，或需要配置 HTTPS，推荐在 Docker 前加一层 Nginx。

### docker-compose 调整

首先修改 `docker-compose.yml`，去掉前端的端口暴露（不再直接对公网开放）：

```yaml
frontend:
  # ...
  # ports:
  #   - "3000:3000"          # 注释掉，改为仅内网访问
  expose:
    - "3000"                 # 仅供同网络的服务访问
```

### Nginx 配置示例

```nginx
server {
    listen 80;
    server_name your-domain.com;

    # 上传文件大小限制。聊天附件单文件上限 20MB（CHAT_UPLOAD_MAX_MB），
    # 菜品图片上限 10MB，且前端上传菜品照片前会先把手机照片压缩到 1MB 以内；
    # 这里按聊天附件的上限留出余量。
    # ⚠️ Nginx 默认只有 1m，不放开会导致手机照片/文件上传直接返回 413。
    client_max_body_size 25m;

    # 前端静态资源
    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # 聊天流式回复（SSE）。必须关闭 Nginx 缓冲，否则 token 会被攒在
    # 缓冲区里、前端仍然看起来像“一次性输出”；工具调用可能耗时较长，
    # 因此把读超时放宽到 10 分钟（后端每 15 秒发送一次心跳）。
    location = /api/chat/stream {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 600s;
    }

    # 电话模式流式语音（WebSocket，后端代理到 DeepSeek TTS 流式接口）。
    # 必须带上 Upgrade / Connection 头，否则 Nginx 会把 WebSocket 握手当成普通
    # HTTP 请求转发导致连接失败；关闭缓冲让 PCM 音频帧即时转发。
    location = /api/voice/tts/ws {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_buffering off;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }

    # API 请求透传（前端用相对路径 /api/，Nginx 直接转发）
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    # 上传的菜品图片与聊天附件（后端 /files 静态目录）。
    # 旧版前端没有 /files 代理，必须配置这一段才能显示图片/附件；
    # 新版前端也会经 BACKEND_INTERNAL_URL 在 Next.js 内部转发，
    # 这里直接转发只是少一层代理，二者不冲突。
    location /files/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }

    # 健康检查
    location /health {
        proxy_pass http://127.0.0.1:8000;
    }
}
```

> 修改后执行 `nginx -t && nginx -s reload` 生效。

> 聊天附件以随机 UUID 文件名存放在 `FILES_DIR/chat/`，经 `/files/chat/*` 公开访问（无需登录即可凭链接访问）；删除聊天记录只会删除数据库中的消息与附件快照，**不会自动删除磁盘上的文件**，如需清理请手动删除 `data/files/chat/`。

> 配置 HTTPS 可使用 `certbot` + Let's Encrypt 免费证书，此处不再展开。

## 常见问题

### Q: 启动后访问前端页面空白

**A:** 检查 `.env` 中 `NEXT_PUBLIC_API_URL` 是否设置为空。在 Docker + Nginx 部署下，应保持为空，前端用相对路径 `/api/` 向后端发请求。

### Q: 后端日志显示 LLM API 超时/连不上

**A:** 检查 API Key 是否正确、网络是否能访问对应的 API 地址。使用 Ollama 时注意容器内需用 `host.docker.internal` 而非 `localhost`。

### Q: 手机上（含安卓 App）上传图片或文件失败

**A:** 依次检查：

1. **Nginx 请求体限制（最常见）**：Nginx 默认 `client_max_body_size 1m`，手机照片或聊天附件通常是几 MB 到 20MB，请求在到达后端前就被 `413 Request Entity Too Large` 拒绝。在 `server` 块中设置 `client_max_body_size 25m;`，执行 `nginx -t && nginx -s reload`。
2. **后端大小限制**：聊天附件单文件上限为 20MB（`CHAT_UPLOAD_MAX_MB`），超出时后端返回 413 和中文提示；菜品图片前端上传前会自动压缩到 1MB 以内（`frontend/src/lib/image-utils.ts`）。若仍失败，页面会显示具体原因（HTTP 状态码 / 后端返回的 detail）。
3. 如果后端 8000 端口直接暴露给公网（不经 Nginx），则不受第 1 项影响，按前端提示排查即可。

### Q: 菜品上传成功但图片显示不出来

**A:** 先确认 `/files/` 由谁处理。用一条**已上传**的菜品图片地址（数据库里 `image_url` 形如 `/files/menu/<uuid>.jpg`）检查：

```bash
curl -I http://你的地址/files/menu/<实际文件名>.jpg
```

- `Content-Type: image/...`：正常；
- `Content-Type: text/html` 的 404：请求落到了 Next.js，且前端还没有 `/files` 转发（旧版前端）；
- `Content-Type: application/json` 的 404：请求已到后端，但文件不存在（文件名写错或数据目录没挂载）；
- 注意：请求**不存在**的文件时，两种转发方式都会返回 404（`text/plain` 或 `application/json`），不能只凭 404 判断“没转发”。

修复方式（任选其一）：

- Nginx 增加 `location /files/ { proxy_pass http://127.0.0.1:8000; }`（见上方示例）；
- 重新部署新版前端：Next.js 会用 `BACKEND_INTERNAL_URL`（Docker Compose 已配置为 `http://backend:8000`）在内部转发 `/files/*`。

### Q: 如何更新到最新版本？

```bash
bash deploy.sh
```

脚本会自动拉取代码、只重建改动过的服务并清理旧镜像。依赖层和 npm 缓存会被复用，不会每次重新下载全部依赖。详见 [增量部署](#增量部署日常更新)。

### Q: 端口被占用

**A:** 修改 `docker-compose.yml` 中的端口映射，如 `"8001:8000"` 将容器 8000 端口映射到宿主机 8001。

### Q: 镜像构建失败

**A:** Dockerfile 中配置了阿里云 pip 源和 npmmirror 镜像源，如果你的网络无法访问这些源，请修改：

- `Dockerfile.backend`：删除或替换 `pip config set` 两行
- `Dockerfile.frontend`：删除 `npm config set registry` 行

### Q: 如何查看 AI 对话调试信息？

**A:** 临时将 `.env` 中 `DEBUG=true`，然后重启：

```bash
docker compose restart backend
docker compose logs -f backend
```

> 排查完成后请改回 `DEBUG=false`。
