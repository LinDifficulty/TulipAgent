# 🌷 TulipAgent

一个贴心的个人AI助理，专为情侣设计，提供日程管理、纪念日、待办事项等服务。

## ✨ 功能特性

### 🗓️ 日程管理
- 创建、查看、编辑、删除日程事件
- 提前提醒设置
- 重复事件支持

### 📝 待办事项
- 创建待办任务
- 分配给指定用户
- 优先级设置（高/中/低）
- 完成状态追踪

### 💬 智能对话
- 自然语言交互
- 自动调用相关工具
- 流式输出：先显示灰色思考过程/工具调用，答案开始后自动收起
- 多轮对话支持
- 上下文记忆

### 📎 文件编辑
- 聊天里收到文件后，可以直接让助理读取、修改或新建文件
- 支持文本/代码/Markdown/CSV/JSON、Word(.docx)、Excel(.xlsx)、PPT(.pptx)
- 修改结果另存为新文件并给出下载链接，不覆盖原上传文件
- PDF 正文编辑和图片编辑暂不支持

### 🔔 消息通知
- 后端定时扫描日程提醒、待办到期、纪念日（提前 3 天 / 1 天 / 当天）、工作任务到期，按共享范围写入站内通知
- 新增共享即时通知：日程 / 待办 / 纪念日 / 工作任务 / 水电抄表 / 购物清单 / 愿望 / 菜单新共享给成员（指定共享或组内共享，愿望仅支持指定共享）时，写入「共享提醒：xxx与你共享了…」通知；拍照批量录入会按接收人合并成一条汇总通知
- 顶部栏铃铛 + 未读角标、通知中心（全部已读 / 清空已读 / 删除），点击通知跳转到对应模块
- 移动端额外弹出系统本地通知（Android：AlarmManager 后台轮询；HarmonyOS：WorkScheduler 后台任务）

### 🎤 语音对话（电话模式）
- 聊天输入框右侧的电话按钮进入全屏电话模式，像豆包一样实时对话：
  - **边说边出字**：本地断句（VAD）的同时约每 1.4 秒刷新一次实时转写预览，停顿约 0.65 秒成句后立即识别并自动发送
  - **边生成边播报（流式 TTS）**：AI 回复流式显示，文字分段实时送入 DeepSeek 流式语音合成（WebSocket：`/api/voice/tts/ws` 转发到 `wss://api.deepseek.com/v1/tools/tts`），返回的 24kHz PCM 音频边收边播，首帧到达即开口；流式连接不可用时自动回退为整段 HTTP 合成
  - **极速非思考模式**：电话模式强制关闭 DeepSeek 深度思考（`thinking: {"type": "disabled"}`）并使用最快模型（`DEEPSEEK_CALL_MODEL`，默认 `deepseek-flash`），优先保证接话速度
  - **随时打断**：AI 思考或说话时可以直接开口打断，也可以点麦克风打断或静音；点右上角「字」可切换为打字发送
- 通话界面：可选择情景（日常闲聊 / 暖心陪伴 / 效率助手 / 睡前闲聊）和播报音色（温柔女声 / 沉稳男声）；信息面板可关闭「开口打断」（若回声误触发），电话模式下 AI 会用简短自然的口语回答；挂断后本轮转写与回复会写入当前聊天会话
- 聊天消息的助手回复保留一键语音播报 / 停止（DeepSeek TTS）
- 由 `VOICE_ENABLED` 控制显示，未配置 DeepSeek API Key 时自动隐藏

### 💝 愿望清单
- 记录心愿（wish）与礼物（gift），支持价格、链接、备注和状态（想要 / 已准备 / 已实现）
- **默认不共享**（仅自己可见），也可以指定共享给部分同组成员；不支持组内共享

### 🍽️ 家庭小馆 · 今天吃什么
- 点菜页「今天吃什么」：按最近点过的菜单降低重复率，结合分类搭配和口味标签推荐 1~4 道菜
- 支持换一批、一键加入购物车或直接按推荐下单；聊天里也可以让助理推荐

### 🔍 全局搜索与长期记忆管理
- 全局搜索（Ctrl/Cmd+K 或侧边栏搜索按钮）跨日程、待办、纪念日、工作日志、任务、购物、水电、菜品、菜单、愿望、长期记忆、聊天记录搜索
- 用户菜单 →「长期记忆」可查看、新增、编辑、删除 AI 记住的内容（长期记忆仅自己可见，只有本人可修改）

### 📴 移动端离线查看
- 在线时自动缓存只读离线快照（日程、待办、纪念日、任务、购物、愿望、菜品、未读通知、长期记忆）
- 断网后可查看缓存；Android 服务器不可达时的兜底页也会展示最近一次快照（所有写操作仍需联网）

> 注：快递追踪功能已停用（后端路由、调度任务与前端入口已注释保留，便于日后恢复）；证件档案功能在当前代码中不存在。

## 🛠️ 技术栈

### 后端
- **FastAPI** - Web 框架
- **LangGraph** - Agent 编排
- **LangChain** - LLM 工具链
- **SQLAlchemy** - ORM
- **SQLite** - 数据库

### 前端
- **Next.js 16** - React 框架
- **Tailwind CSS** - 样式
- **Radix UI** - 组件库

### 移动端
- **Capacitor 8** - Android 原生壳（远程加载 + 应用内自更新）
- **ArkWeb（HarmonyOS NEXT）** - 鸿蒙原生壳（Stage 模型混合壳）

## 🚀 快速开始

### 1. 环境准备

确保已安装：
- Python 3.12+
- Node.js 20.9+
- npm 或 yarn

### 2. 后端设置

```bash
# 安装依赖
cd TulipAgent
pip install -e .

# 配置环境变量
cp .env.example .env
# 编辑 .env 文件，设置 LLM 配置

# 启动后端
python main.py
```

后端将在 http://localhost:8000 启动
API 文档：http://localhost:8000/docs

### 3. 前端设置

```bash
# 进入前端目录
cd frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev
```

前端将在 http://localhost:3000 启动

### 4. LLM 配置

项目使用工厂模式支持多种 LLM 提供商，在 `.env` 文件中配置：

#### 方案一：DeepSeek API (推荐，性价比高)
```env
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=your-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

#### 方案二：OpenAI API
```env
LLM_PROVIDER=openai
OPENAI_API_KEY=your-api-key
OPENAI_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
```

#### 方案三：本地模型 (Ollama)
```bash
# 安装 Ollama
# https://ollama.ai

# 拉取模型
ollama pull qwen2.5:7b
```

```env
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5:7b
```

### 5. 测试 LLM 连接

启动后端后，可以通过 API 测试 LLM 连接：

```bash
# 查看 LLM 配置
curl http://localhost:8000/api/llm/config

# 测试连接
curl -X POST http://localhost:8000/api/llm/test

# 查看可用提供商
curl http://localhost:8000/api/llm/providers
```

## 📱 移动端 App（Android / HarmonyOS）

Web 端之外提供 Android 与 HarmonyOS NEXT 两个原生壳，均采用**远程加载**模式：App 内的 WebView / ArkWeb 直接打开公网部署的前端页面，前端改动重新部署后自动生效，无需重新打包；只有修改原生壳配置或服务器地址时才需要重新构建。

### 🤖 Android（Capacitor）

工程位于 `frontend/android/`，详细说明见 [docs/android-app.md](docs/android-app.md)。

- **远程加载**：WebView 加载 `frontend/capacitor.config.ts` 中 `server.url` 配置的地址，服务器不可达时展示本地兜底页 `frontend/android-web/index.html`
- **应用内自更新**：启动后自动检查一次（从后台回到前台且距上次检查超过 30 分钟时也会重新检查），请求 `GET /api/app/update`，有新版本时弹窗展示更新说明，下载 APK 后校验 SHA-256 / 包名 / versionCode 并调起系统安装器；用户头像菜单中的「检查更新」可手动触发
- **原生能力**：硬件返回键逐级关闭弹窗 / 返回页面（无历史时退到后台）、照片与文件选择上传、文件下载
- **本地通知 / 后台轮询**：`LocalNotify` 原生插件弹出系统通知，`AlarmManager` 约每 15 分钟后台拉取未读通知并刷新离线快照（需要 `POST_NOTIFICATIONS`、`RECORD_AUDIO` 等新权限）
- **离线兜底页**：服务器不可达时展示最近一次缓存的只读离线快照
- **语音通话（电话模式）**：HTTP 页面下 WebView 没有 `getUserMedia`，改由原生 `AudioRecord` 持续采集 16kHz PCM，网页每 80ms 轮询增量并做本地断句，再把每段语音上传识别（TTS 播报仍走网页音频）
- **发布要求**：每次发布必须使用固定 release 签名并递增 `frontend/android/version.properties` 中的 `VERSION_CODE`，否则已安装的旧版无法覆盖升级（签名文件不进仓库）

```bash
cd frontend
npm run android:sync     # 同步 Capacitor 工程（修改 android-web / 原生插件后执行）
npm run android:open     # 用 Android Studio 打开 frontend/android
npm run android:build    # 命令行构建 debug APK

# 构建签名 release APK（在 frontend/android 目录执行）
./gradlew assembleRelease --no-daemon

# 发布到更新通道（在仓库根目录执行，详见 docs/android-app.md）
bash scripts/publish_apk.sh frontend/android/app/build/outputs/apk/release/app-release.apk \
  --changelog "更新说明"
```

`.github/workflows/android-build.yml` 支持在 GitHub Actions 上云端构建签名 release APK（`workflow_dispatch`，需在仓库 Secrets 配置签名信息）。

### 🔷 HarmonyOS NEXT（ArkWeb 混合壳）

工程位于 `harmony/`（Stage 模型，bundle `com.tulipagent.app`），详细说明见 [docs/harmony-app.md](docs/harmony-app.md)。

- **ArkWeb 混合壳**：加载与 Android 端相同的公网前端地址，已开启 `domStorageAccess`，网页 `localStorage` 中的登录态可持久化
- **原生能力**：图片走系统相册选择器、其他文件走系统文件选择器（最多 6 个）；下载交给系统浏览器；返回键优先回退 WebView 历史（无历史则退到后台）；主文档加载失败时显示「无法连接服务器 + 重试」遮罩
- **原生桥接与通知**：`javaScriptProxy` 注入 `window.TulipNative`（登录态同步、系统通知、离线快照）；`WorkSchedulerExtensionAbility` 约每 30 分钟后台轮询未读通知并弹系统通知，点击通知跳转到对应模块；麦克风权限用于电话模式实时语音通话
- **构建**：用 DevEco Studio 打开 `harmony/` 构建并配置自动签名，或命令行执行 `bash scripts/build_hap.sh release` 生成未签名 HAP（输出到 `dist/TulipAgent-<版本>-release-unsigned.hap`）

```bash
cd frontend && npm run harmony:assets   # 从 src/app/icon.png 重新生成 HAP 图标
bash scripts/build_hap.sh release       # 构建未签名 HAP（需本机安装 DevEco Studio）
```

> 两端均为远程加载模式，暂不支持离线冷启动（断网时可查看只读离线快照）；后台通知基于本地定时轮询，未接入 FCM / 华为 Push 远程推送；HarmonyOS 端暂不支持应用内自更新（壳更新需重新签名安装）。

## 📁 项目结构

```
TulipAgent/
├── backend/
│   ├── app/
│   │   ├── agent/          # Agent 核心
│   │   │   ├── graph.py    # LangGraph 工作流
│   │   │   ├── tools.py    # 工具定义
│   │   │   ├── prompts.py  # 提示词
│   │   │   └── llm_factory.py  # LLM 工厂
│   │   ├── models/         # 数据模型
│   │   ├── routers/        # API 路由
│   │   ├── config.py       # 配置
│   │   ├── database.py     # 数据库
│   │   └── main.py         # 应用入口
│   └── tests/              # 测试文件
├── frontend/
│   ├── src/
│   │   ├── app/            # 页面
│   │   ├── components/     # 组件
│   │   ├── hooks/          # Hooks
│   │   └── lib/            # 工具函数
│   ├── android/            # Android 工程（Capacitor，见 docs/android-app.md）
│   ├── android-web/        # Android 服务器不可达时的离线兜底页
│   └── package.json
├── harmony/                # HarmonyOS NEXT 工程（ArkWeb 壳，见 docs/harmony-app.md）
├── scripts/                # 发布脚本（publish_apk.sh / build_hap.sh）
├── docs/                   # 部署与客户端文档（android-app.md / harmony-app.md / docker-deployment.md）
├── data/                   # 数据存储
├── .env                    # 环境变量
├── pyproject.toml          # Python 配置
└── README.md
```

## 🧪 运行测试

### 后端测试
```bash
# 安装测试依赖
pip install -e ".[dev]"

# 运行测试
pytest

# 运行带覆盖率的测试
pytest --cov=backend --cov-report=html
```

### 前端测试
```bash
cd frontend
npm run lint
```

## 📝 API 文档

启动后端后访问：
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### 主要 API 端点

#### 聊天
- `POST /api/chat/send` - 发送消息
- `POST /api/chat/stream` - 流式发送消息（SSE：思考过程 + 最终回复增量）
- `GET /api/chat/welcome` - 获取欢迎消息
- `GET /api/chat/conversations` - 获取会话历史列表

#### 日程
- `POST /api/events/` - 创建事件
- `GET /api/events/` - 获取事件列表
- `PUT /api/events/{id}` - 更新事件
- `DELETE /api/events/{id}` - 删除事件

#### 待办
- `POST /api/todos/` - 创建待办
- `GET /api/todos/` - 获取待办列表
- `POST /api/todos/{id}/complete` - 完成待办
- `DELETE /api/todos/{id}` - 删除待办

#### 纪念日
- `POST /api/anniversaries/` - 创建纪念日
- `GET /api/anniversaries/` - 获取纪念日列表
- `PUT /api/anniversaries/{id}` - 更新纪念日
- `DELETE /api/anniversaries/{id}` - 删除纪念日

#### LLM 配置
- `GET /api/llm/config` - 获取当前 LLM 配置
- `GET /api/llm/providers` - 获取可用提供商列表
- `POST /api/llm/test` - 测试 LLM 连接
- `POST /api/llm/reset` - 重置 LLM 配置

#### 应用更新
- `GET /api/app/update` - 检查 App 是否有新版本（Android 应用内自更新使用，无需登录）

#### 消息通知
- `GET /api/notifications/` - 通知列表（支持 `unread_only`、`limit`）
- `GET /api/notifications/unread-count` - 未读通知数量
- `POST /api/notifications/{id}/read` - 标记单条已读
- `POST /api/notifications/read-all` - 全部标记已读
- `DELETE /api/notifications/read` - 清空已读通知
- `DELETE /api/notifications/{id}` - 删除通知

#### 语音（DeepSeek ASR / TTS）
- `GET /api/voice/status` - 语音能力是否可用
- `POST /api/voice/transcribe` - 上传 WAV / Ogg Opus 录音转文字
- `POST /api/voice/tts` - 文字合成语音（返回 `audio/wav`）
- `WS /api/voice/tts/ws` - 流式语音合成（首条 JSON 携带登录 token 鉴权，发送文字分段与 `finish_text`，服务端实时转发 24kHz PCM 音频帧并以 `finish` 事件结束）

#### 愿望 / 礼物清单（默认不共享，可选指定共享）
- `POST /api/wishes/` - 创建（默认 `scope="personal"` 不共享；传 `shared_with` 或 `scope="shared"` 可指定共享给至少一位同组成员，创建者没有家庭组时可按账号 ID 指定）
- `GET /api/wishes/` - 列表（可按 `status` / `category` 筛选）
- `PUT /api/wishes/{id}` - 编辑（创建者或管理员；可修改共享范围，`scope="personal"` 或 `shared_with=[]` 取消共享）
- `POST /api/wishes/{id}/status` - 标记状态（想要 / 已准备 / 已实现）
- `DELETE /api/wishes/{id}` - 删除（创建者或管理员）

#### 家庭小馆推荐
- `GET /api/menu/recommend?count=3&attempt=0&exclude_ids=1,2` - 今天吃什么推荐

#### 全局搜索 / 长期记忆 / 离线快照
- `GET /api/search?q=关键词&limit=5` - 跨模块全局搜索
- `GET/POST/PUT/DELETE /api/memories/...` - 长期记忆管理
- `GET /api/offline/snapshot` - 当前账号的只读离线快照

## 🎯 使用示例

### 通过对话使用
```
用户: 帮我创建一个明天下午3点的会议
助手: ✅ 已创建事件「会议」，时间：2026-06-14 15:00

用户: 添加一个待办，周末买菜
助手: ✅ 已添加待办「周末买菜」
```

### 直接调用 API
```bash
# 创建事件
curl -X POST http://localhost:8000/api/events/ \
  -H "Content-Type: application/json" \
  -d '{"title": "约会", "start_time": "2026-06-14 19:00"}'

```

## 🔧 配置说明

### 环境变量

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| LLM_PROVIDER | LLM 提供商 | deepseek |
| DEEPSEEK_API_KEY | DeepSeek API 密钥 | - |
| DEEPSEEK_BASE_URL | DeepSeek API 基础 URL | https://api.deepseek.com |
| DEEPSEEK_MODEL | DeepSeek 模型名 | deepseek-flash |
| DEEPSEEK_CALL_MODEL | 电话模式专用模型（强制关闭深度思考） | deepseek-flash |
| OPENAI_API_KEY | OpenAI API 密钥 | - |
| OPENAI_BASE_URL | OpenAI API 基础 URL | https://api.openai.com/v1 |
| LLM_MODEL | OpenAI 模型名 | gpt-4o-mini |
| OLLAMA_BASE_URL | Ollama 服务地址 | http://localhost:11434 |
| OLLAMA_MODEL | Ollama 模型名 | qwen2.5:7b |
| LLM_TEMPERATURE | LLM 温度参数 | 0.7 |
| LLM_MAX_TOKENS | 最大 token 数 | 2000 |
| DATABASE_URL | 数据库连接字符串 | sqlite+aiosqlite:///./data/sqlite/tulipagent.db |
| VOICE_ENABLED | 是否启用语音（DeepSeek ASR / TTS） | true |
| DEEPSEEK_VOICE_BASE_URL | 语音接口单独地址（留空沿用 DEEPSEEK_BASE_URL） | - |
| DEEPSEEK_TTS_VOICE | TTS 音色（stella / tide） | stella |
| NOTIFICATION_SCAN_INTERVAL_SECONDS | 站内提醒扫描间隔（秒） | 60 |
| DEBUG | 调试模式 | true |

### LLM 工厂模式

项目使用工厂模式支持多种 LLM 提供商：

```python
from backend.app.agent.llm_factory import get_llm, get_llm_info

# 获取当前配置的 LLM
llm = get_llm()

# 获取指定提供商的 LLM
llm = get_llm("deepseek")
llm = get_llm("openai")
llm = get_llm("ollama")

# 获取 LLM 配置信息
info = get_llm_info()
```

支持的提供商：
- **deepseek** - DeepSeek API (推荐，性价比高)
- **openai** - OpenAI API
- **ollama** - Ollama 本地模型

## 📌 注意事项

1. **数据安全**：所有数据存储在本地，不会上传到云端
2. **LLM 选择**：推荐使用 DeepSeek API，性价比高且支持中文
3. **备份**：定期备份 `data/` 目录
4. **性能**：本地模型需要较好的硬件配置

## 🤝 贡献

欢迎提交 Issue 和 Pull Request！

## 📄 许可证

MIT License
