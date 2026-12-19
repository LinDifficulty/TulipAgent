# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

TulipAgent (🌷) is a personal AI assistant designed for couples. It combines an LLM chat agent with structured data domains: schedule events, todos, express packages, anniversaries, work logs, work tasks, rental utilities (meter readings), shopping lists, group dish ordering「家庭小馆」(menu library + generated menus), and long-term memory. All UI text and agent prompts are in **Chinese** — keep new user-facing strings in Chinese.

## Tech Stack

- **Backend**: FastAPI + LangGraph (agent orchestration) + LangChain + async SQLAlchemy + aiosqlite. Python 3.12, managed with `uv` (`.python-version`, `uv.lock`).
- **Frontend**: Next.js **16** (App Router) + React 19 + Tailwind CSS 4 + Radix UI. (The README says "Next.js 14" — that is outdated.)
- **⚠️ Next.js 16 caveat**: per `frontend/AGENTS.md`, this version has breaking changes vs. what you may know from training data. Before writing frontend code, consult the guides in `frontend/node_modules/next/dist/docs/`. One already-visible change: `middleware.ts` was renamed to `proxy.ts` (`frontend/src/proxy.ts`).

## Commands

### Backend (from project root)

```bash
uv run main.py            # start dev server, http://localhost:8000, docs at /docs
python main.py            # same, without uv

pytest                    # all tests (asyncio_mode=auto, testpaths=backend/tests)
uv run pytest --tb=short -q
pytest backend/tests/test_events.py                  # single file
pytest backend/tests/test_events.py::test_create_event   # single test
uv run pytest --cov=backend --cov-report=html        # with coverage
```

Tests use a separate SQLite DB at `./data/sqlite/test.db` (see `backend/tests/conftest.py`).

### Frontend (in `frontend/`)

```bash
npm run dev       # http://localhost:3000
npm run build
npm run lint
npx tsc           # type check (no build required)

# Android (Capacitor, remote-load mode — see docs/android-app.md)
npm run android:assets   # regenerate icons/splash (sharp + SVG)
npm run android:sync     # cap sync android
npm run android:build    # debug APK via Gradle (needs JDK 21 + Android SDK)
npm run android:open     # open frontend/android in Android Studio

# HarmonyOS NEXT (Stage model, ArkWeb shell — see docs/harmony-app.md; needs DevEco Studio)
cd frontend && npm run harmony:assets   # regenerate HAP icon/startIcon from src/app/icon.png
bash scripts/build_hap.sh release   # unsigned HAP -> dist/TulipAgent-<ver>-release-unsigned.hap
```

`.github/workflows/android-build.yml` builds the signed **release** APK on GitHub Actions (`workflow_dispatch`, requires `ANDROID_KEYSTORE_BASE64` / `ANDROID_KEYSTORE_PASSWORD` / `ANDROID_KEY_ALIAS` / `ANDROID_KEY_PASSWORD` secrets). Version comes from `frontend/android/version.properties`; release signing uses `frontend/android/keystore.properties` locally (both the keystore dir and properties file are gitignored). Publish with `bash scripts/publish_apk.sh <apk> --changelog ... [--remote user@host:dir]`. Release APKs must always use the same keystore and an increasing `VERSION_CODE` so in-app self-update can install over the old version.

The frontend calls the backend at `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`, `src/lib/api.ts`).

### Windows helpers / Docker

- `start.bat` / `stop.bat` — launch/kill backend (`uv run main.py`) + frontend (`npm run dev`) in separate windows.
- `docker compose up -d` — production deployment; see `docs/docker-deployment.md` for the full guide (env from `.env.production.example`).
- 内网访问：后端监听 `0.0.0.0:8000`，`next dev` 默认监听 `0.0.0.0:3000`。未设置 `NEXT_PUBLIC_API_URL` 时，`lib/api-base.ts`（`api.ts` 与 `auth-context.tsx` 共用）按当前页面主机名推导后端地址（`<当前主机>:8000`），手机/平板打开 `http://<电脑IP>:3000` 即可使用；后端 CORS 正则放行私有网段（192.168 / 10 / 172.16-31），`frontend/next.config.ts` 的 `allowedDevOrigins` 同样放行这些网段。若外部设备连不上，检查 Windows 防火墙是否允许 Node.js/Python 的 3000、8000 入站。

## Architecture

### Agent (backend/app/agent/)

LangGraph two-node loop, compiled graph is a module-level singleton:

- `agent` node: builds system prompt (personality + account nickname from DB + relevance-filtered long-term memories) and calls the LLM with all tools bound.
- `tools` node (`ToolNode`): executes tool calls; edge loops back to `agent` until the LLM responds without tool calls.
- `get_agent_graph()` / `reset_agent_graph()` — singleton access; call `reset_agent_graph()` after changing LLM config at runtime.

`llm_factory.py` is a registry-pattern factory supporting `openai`, `deepseek`, `ollama`, selected by `LLM_PROVIDER` env var (DeepSeek/Ollama go through OpenAI-compatible APIs via `langchain_openai.ChatOpenAI`).

`context.py` passes caller identity to tools via `contextvars` (`current_account_id`, `current_group_id`, `current_is_admin`, plus `current_attachment_ids` for the current message's attachments) — set by the chat router before invoking the graph. Every tool reads these and opens its **own** DB session via `async_session_factory` (no session injection into tools).

Tools in `tools.py` are **domain dispatchers** — one tool per domain with an `action` parameter (e.g. `schedule_tool(action="create")`), keeping the LLM tool schema small (15 tools instead of 40+). Register new dispatchers in `get_all_tools()`. Domains: schedule, todos, packages (add/list/detail/refresh/update/delete — `detail` returns the tracking timeline), anniversaries (lunar-aware countdown; accepts `lunar_year`/`lunar_month`/`lunar_day`), work logs (same-day entries merge into a JSON array; per-entry update/delete), work tasks (progress/archive/get), meter readings + rental summary + price config (delegates to `services/rental_service.py`; `scan_meter` reads uploaded meter photos through `services/meter_scan_service.py` — a dedicated vision prompt classifies blue cold-water / red hot-water / visibly different electricity meters, rejects low-confidence or lower-than-last readings, carries forward unscanned meters from the latest reading, and writes the record directly), shopping items (explicit or toggled purchased state), group dish ordering「家庭小馆」(`menu_tool`: menu-library dishes with image/ingredients/tags and orders that snapshot dishes into a generated menu; supports `delete_order`; shares `services/menu_service.py` with the router), memories (save/recall/update/delete — recall with no query lists recent memories; ranked by `memory_utils.score_memory_relevance`; family-group visible only), file editing (`file_tool`: list/read/edit/create for text/code/.docx/.xlsx/.pptx attachments — ownership checked against `current_account_id`, edits always write a new file under `FILES_DIR/chat/generated/`, never overwrite the upload), image processing (`image_tool`: `split` cuts a nine-grid/collage photo into `rows`×`cols` tiles (default 3×3), `auto` detects each picture in an irregular/dense collage (4×4, 9×9, …) from the page-background gutters and crops them one by one, `trim` removes uniform margins, `crop` cuts a percent/pixel region, `info` reports dimensions; results are saved under `chat/generated/`, registered as new `ChatAttachment` rows (so any domain's `scan` can consume them via `attachment_ids`) and recorded in `current_generated_files`), web search (`web_tool`: DeepSeek 官方 Search / Fetch API via `services/web_search_service.py` — `search` queries the web with optional page content, `fetch` reads a URL; results are formatted with source links and capped by `WEB_SEARCH_*` settings; disable with `WEB_SEARCH_ENABLED=false`), plus `get_current_time` and `calculate` (uses `eval` with a character allowlist).

**Photo entry**: every photo-capable domain has a `scan` action (schedule / todo / package / anniversary / work log / task / shopping / menu; rental uses `scan_meter`). Each scan defaults to the current message's images via `current_attachment_ids`, or accepts explicit `attachment_ids`. `services/photo_scan_service.py` holds a per-domain JSON schema + rules and merges records across images; `services/vision_utils.py` provides the shared read-image → call-vision-model → parse-JSON layer (used by both the generic scans and `meter_scan_service.py`). Records are written directly with per-domain validation and dedupe (existing unpurchased shopping/todo/active task/event/title/date/dish/tracking number); menu scans reuse the chat photo URL as the dish `image_url`, and when the user has already said the dish name the agent must pass it as `name` (a single photo/record takes the user's name over the vision guess; if the vision model returns no dish at all, the user's name + the first photo still create the dish) so food photos without readable text are not skipped. Anniversary scans accept Gregorian dates only and skip lunar dates for the agent/user to confirm.

### Sharing & data isolation (the core pattern)

Every domain model (Event, Todo, Package, Anniversary, Task, MeterReading, ShoppingItem) carries three visibility fields:

- `scope`: `"personal"` (creator only) or `"shared"` (default).
- `shared_with`: JSON array of account IDs (targeted sharing), stored as a string.
- `group_id`: when set, item is visible to the whole group.

Resolution rule: `scope=shared` + explicit `shared_with` → `group_id=None`, visible only to the listed accounts; `scope=shared` without `shared_with` → `group_id` set (whole group); `scope=personal` → creator only.

**Exception — 家庭小馆 menu-library dishes (`Dish`)**: dishes are bound only to the family group, never to a user. There is no `scope`/`shared_with` on `Dish`; `created_by` is an uploader record only. Every group member can upload and can edit/delete/toggle any dish in their group; accounts with no group cannot upload and see an empty menu library. Use `build_group_only_filter` / `can_access_group_item` / `can_modify_group_item` for this model.

All visibility/permission logic lives in `backend/app/sharing_utils.py` — use it instead of hand-writing filters:

- `build_access_filter(model, account_id, group_id)` — list-query WHERE clause (creator OR group OR shared_with LIKE).
- `can_access_item(item, account_id, group_id)` — read/act permission (includes shared members).
- `can_modify_item(item, account_id, is_admin)` — edit/delete permission (creator or admin only).

`_resolve_shared_with()` in `tools.py` converts comma-separated IDs/nicknames to the JSON string (nicknames resolved to IDs within the group). Agent dispatchers enforce a unified policy: edit/delete via `can_modify_item` (creator or admin); act-on-shared (complete/toggle/refresh) via admin or `can_access_item`. Routers must apply the same filtering — mirror the existing routers when adding new CRUD endpoints.

### Auth (backend/app/auth.py, routers/auth.py, routers/admin.py)

Token-based auth, **no passwords**. Accounts are created by an admin.

- `get_current_account` FastAPI dependency (Bearer token → Account); `require_admin` checks `role == "admin"`.
- Default admin with token `"admin"` is auto-created on startup if none exists (`main.py:ensure_default_admin`).
- Admin routes (`/api/admin/accounts`, `/api/admin/groups`) manage accounts/groups; groups enable data sharing between accounts.

### Data layer

- Models in `backend/app/models/` (one file per model, all inherit `database.Base`). `database.py` provides the async engine, `async_session_factory`, `init_db()` (auto-creates tables on startup), and the `get_db()` FastAPI dependency.
- SQLite at `./data/sqlite/tulipagent.db`; other data dirs: `./data/chroma/`, `./data/files/` (created by `ensure_data_dirs()`).
- Menu dish images are uploaded via `POST /api/menu/upload` (multipart, JPG/PNG/WebP/GIF ≤10MB, format detected from magic bytes rather than the client `Content-Type` — Android WebViews often report `application/octet-stream`/`image/jpg`) into `FILES_DIR/menu/` and served publicly at `/files` (StaticFiles mount in `main.py`). The frontend compresses photos to <1MB (≤1600px JPEG) before uploading in `frontend/src/lib/image-utils.ts` so they fit behind a default 1MB Nginx `client_max_body_size`. The DB stores relative URLs such as `/files/menu/<uuid>.jpg`; the frontend resolves them with `menuFileUrl()`. In production the Next.js route handler `frontend/src/app/files/[...path]/route.ts` forwards `/files/*` to `BACKEND_INTERNAL_URL` (set in docker-compose) unless Nginx proxies that path directly — both must work because otherwise images 404 over the public deployment. The route accepts Unicode filename segments (generated files keep Chinese names such as `报告_已修改.docx`) while still rejecting path separators and control characters.
- **Chat attachments**: `ChatAttachment` (`backend/app/models/chat_attachment.py`, table `chat_attachments`) stores uploader, cleaned filename, `chat/<uuid>.<ext>` stored path, public `/files/chat/...` URL, MIME type, size, `kind` (`image`/`file`), extracted text + note (`extracted_text`/`extraction_note`) and a vision-generated `description`. Non-image files always land as `<uuid>.bin` (with their real MIME type) so uploaded HTML/SVG can never be rendered same-origin (XSS). `Conversation.attachments` keeps a per-message JSON snapshot of attachment metadata, so reopening a history conversation still shows thumbnails/download cards; when a cold session is rebuilt in memory, attachment text is re-injected newest-first under the `CHAT_MAX_TOTAL_EXTRACT_CHARS` budget. Uploads run in a small thread pool and parsing is capped by timeout/page/row limits so large files do not block the event loop; only the latest image message keeps its base64 blocks in the in-memory session, older images are replaced with text placeholders. Uploaded files are public under `/files` and are **not** deleted when a chat record is deleted. Deployments behind Nginx need `client_max_body_size 25m;` (chat attachments allow up to 20MB per file; see `docs/docker-deployment.md`). Messages with attachments also inject an `【附件清单】` (id / filename / MIME) so the agent can address files by id; `file_tool` (`services/file_edit_service.py`) only reads/edits attachments owned by `current_account_id`, and every edit/create writes a **new** file under `FILES_DIR/chat/generated/<uuid>/<filename>` (URL `/files/chat/generated/...`, Chinese filenames allowed) instead of overwriting the upload. If the model forgets the link, `_generated_files_suffix()` in `routers/chat.py` appends a「📎 已生成文件」section before persisting/streaming the final answer. Supported editing: text/code/Markdown/CSV/JSON, `.docx`, `.xlsx`, `.pptx`; PDF body editing is not supported, and images are never edited in place — `image_tool` only splits/crops them into new files.
- Time conventions: "today"/business-date logic uses the Shanghai timezone (`SHANGHAI_TZ` in `tools.py`); `created_at`/`updated_at` columns use UTC.

### Routers (backend/app/routers/)

Registered in `backend/app/main.py`: `auth`, `admin`, `chat`, `events`, `todos`, `packages`, `anniversaries`, `work_logs`, `rentals`, `tasks`, `llm`, `memory`, `shopping`, `menu`, `app_update`, `workbench`.

- `chat.py`: `POST /api/chat/send` (REST; `message` may be empty when `attachment_ids` are present, max 6 attachments per message) and `POST /api/chat/stream` (SSE variant used by the web UI — same request body; events are `meta` → `trace`/`delta`/`demote`* → `done`/`error`, implemented by `services/chat_stream.py`). `AgentStreamRunner` consumes `graph.astream(..., stream_mode=["messages", "updates"])`: `messages` yields token chunks (including DeepSeek `reasoning_content`, preserved by the `ReasoningChatOpenAI` subclass in `llm_factory.py`), `updates` yields node completions used to detect tool calls/results and the final no-tool-call answer. Text streamed before a tool call is retracted with a `demote` event and moved into the gray thinking panel; idle periods get a heartbeat `: ping` comment every 15s. The full reasoning trace and thinking duration are persisted on `Conversation.reasoning` / `Conversation.reasoning_ms` (auto-migrated columns) and returned by `GET /api/chat/conversations/{id}`. `POST /api/chat/upload` (multipart, ≤ `CHAT_UPLOAD_MAX_MB` = 20MB per file, empty file 422; images detected by magic bytes JPG/PNG/GIF/WebP, non-images saved as `.bin`; non-images are text-extracted on upload by `services/file_extract.py` — PDF/Word/Excel/PPT/plain text/code, capped at `CHAT_MAX_EXTRACT_CHARS` = 20000 chars per file, missing parser libs degrade to a Chinese note), `GET /api/chat/welcome`, `GET /api/chat/conversations[/{id}]` (persisted via `Conversation` model). Vision strategy (`services/chat_files.py`): `LLM_VISION_ENABLED=auto|true|false` (auto = provider/model heuristic; DeepSeek `deepseek-flash` is detected as vision-capable, `deepseek-v4-flash` is text-only) decides whether the main model gets images directly as OpenAI multimodal blocks; otherwise a separate vision model produces a Chinese description (`VISION_MODEL`, DeepSeek defaults to `DEEPSEEK_VISION_MODEL=deepseek-flash`; `VISION_PROVIDER`/`VISION_API_KEY`/`VISION_BASE_URL` fall back to the main provider); with no vision model the main model is told the image cannot be read rather than guessing. Live chat sessions are an in-memory `SessionStore` keyed by account (cross-account isolation) with TTL/capacity eviction — **lost on restart**. Agent failures are caught and returned as a friendly Chinese fallback reply. Deployments behind Nginx must disable buffering for `/api/chat/stream` (`proxy_buffering off`) — see `docs/docker-deployment.md`.
- `packages.py`: Kuaidi100 tracking integration (`services/package_service.py` — carrier auto-detect via API with local regex fallback; multi-endpoint status query). `scheduler.py` runs an APScheduler `AsyncIOScheduler` (started/stopped in FastAPI lifespan) that refreshes **all** packages (including delivered/failed) every 60 minutes.
- `rentals.py`: meter readings + monthly cost breakdown using per-unit prices from settings (`ELECTRICITY_PRICE`, `COLD_WATER_PRICE`, `HOT_WATER_PRICE`).
- `menu.py`: group dish ordering「家庭小馆」 — dish catalog (`/api/menu/dishes`, with image upload; **dishes belong to the group only, so any group member can create/edit/delete any dish**), orders (`/api/menu/orders`) whose items are **snapshots** of dishes (name/image/category/ingredients survive dish edits/deletes), and `POST /api/menu/orders/{id}/shopping-list` (aggregates snapshot ingredients, dedupes against visible unpurchased shopping items, mirrors the order's sharing scope). Orders still use personal/targeted/group sharing and have **no status/workflow** — anyone with access can keep adding, adjusting or removing dishes. Business rules live in `services/menu_service.py`.
- `app_update.py`: `GET /api/app/update?platform=android&version_code=N` (public, no auth) reads `FILES_DIR/releases/<platform>/latest.json` (`version_code`, `version_name`, `apk`, `sha256`, `size`, `changelog`, `force`, optional `min_version_code`) and returns `has_update` + `/files/releases/<platform>/<apk>` URL; `force` or `min_version_code` forces the update (client dialog cannot be dismissed). Manifests/APKs are produced by `scripts/publish_apk.sh`.
- `workbench.py`: workbench module preferences (order + show/hide state) stored per account in the `workbench_preferences` table (one row per account, `modules` JSON list, `WorkbenchPreference` model). `GET /api/workbench/preferences` returns `{"modules": null}` when the account has never saved (frontend fills defaults), otherwise the ordered list; `PUT /api/workbench/preferences` replaces the whole list (validates key format `^[a-z][a-z0-9_-]*$`, ≤64 chars, ≤100 modules, no duplicates; module keys are NOT whitelisted server-side so new frontend modules need no backend change). Deleting an account also deletes its preference row (`admin.py`).
- `llm.py`: LLM config introspection/test/reset.

### Frontend (frontend/src/)

- `contexts/auth-context.tsx`: `AuthProvider`; token in `localStorage` (`tulip_token`); `useAuth()` exposes `isAuthenticated`, `isAdmin`, `login`, `logout`.
- `lib/api.ts`: **all** backend API calls live here as typed functions over `authFetch()`, which attaches the Bearer token and redirects to `/login` on 401. Add new API functions here.
- `lib/data-events.ts`: in-process event bus (`emitDataChange(domain)` / `useDataChangeListener(domain, cb)`) for cross-component refresh — call `emitDataChange` after any mutation so all lists of that domain refresh.
- `lib/toast.ts` + `components/ui/toaster.tsx`: global top toast (`showToast(message, tone?, duration?)`), auto-dismisses after ~2.8s. Use it for success/action feedback instead of persistent inline notice banners; load-failure banners can stay inline.
- Pages: `/` (chat + work hub with tabs for events/todos/packages/anniversaries/work-logs/tasks/rentals/shopping/menu), `/login`, `/admin`.
- Workbench customization (`components/work/work-modules.ts`, `work-hub.tsx`, `module-settings-dialog.tsx`): module order + visibility are persisted per account in the database (`getWorkbenchPreferences` / `saveWorkbenchPreferences` in `lib/api.ts`). `localStorage` key `tulip_work_modules_<accountId>` is only a cache for instant render, and legacy localStorage data is migrated to the DB once when the server reports no saved row (`modules: null`). The 「自定义」 dialog is only enabled after DB sync completes; a failed sync keeps `synced=false` (no cache → inline error + 重试; with cache → cached list stays visible with a 同步失败 banner + 重试). Saves await the PUT and keep the dialog open on failure, `emitDataChange("workbench")` keeps the two mounted `WorkHub` instances (desktop + mobile) in sync, and deleting an account removes both its DB preference row and the localStorage cache (`admin.py` / `app/admin/page.tsx`).
- `proxy.ts`: route guard (basic; real auth enforcement is client-side via AuthContext).
- **Android app**: `capacitor.config.ts` + `android/` (generated) + `android-web/index.html` (offline error page). Remote-load mode: the WebView opens the public deployment (`server.url`), so web changes ship without rebuilding the APK; changing the URL or native config does require a rebuild. API calls stay same-origin (`/api/...`), so no CORS changes are needed. Cleartext HTTP is explicitly enabled (`cleartext`, `usesCleartextTraffic`). Icons/splash come from `scripts/generate-android-assets.mjs`. **In-app self-update**: local Capacitor plugin `AppUpdaterPlugin` (registered in `MainActivity.onCreate` before `super.onCreate`) downloads the APK into `cacheDir/updates/`, verifies SHA-256 / package name / higher versionCode, and launches the system installer via the existing `${applicationId}.fileprovider` (`REQUEST_INSTALL_PACKAGES` permission); it opens the "install unknown apps" settings page when needed and emits `downloadProgress` events. Web side: `lib/app-updater.ts` (Capacitor bridge wrapper) + `components/system/app-update-gate.tsx` (mounted in root layout: auto-check on launch and every 30 min on return to foreground, listens for the `tulip:check-app-update` event from the 检查更新 button in `user-menu.tsx`). `lib/api.ts` has `checkAppUpdate()`. `gradle-wrapper.properties` is pinned to Gradle 9.5.1 (AGP 8.13 is incompatible with Gradle ≥ 9.6) via the Tencent mirror with a SHA-256 check. Full guide: `docs/android-app.md`. Hardware back is handled natively (`MainActivity` via `OnBackPressedDispatcher` → `window.__tulipHandleBack()`): the web side (`frontend/src/lib/back-navigation.ts`) closes the topmost overlay, then page-level handlers unwind menu views/tabs, and the native fallback goes through WebView history or backgrounds the app.
- **HarmonyOS app**: `harmony/` is a HarmonyOS NEXT Stage-model ArkTS project (bundle `com.tulipagent.app`, modelVersion 6.0.0, compile SDK API 26 / compatible 5.0.0(12)). `entry/src/main/ets/pages/Index.ets` is an ArkWeb hybrid shell loading `http://47.93.205.87/` (`APP_URL`): `Web` with `javaScriptAccess`/`domStorageAccess`/`databaseAccess`/`fileAccess`/`mixedMode(All)`, `onShowFileSelector` (PhotoViewPicker for images, DocumentViewPicker for other files, up to 6), `onDownloadStart` → system browser via `startAbility`, `onBackPress` → WebView history, main-frame `onErrorReceive` retry overlay; `ohos.permission.INTERNET` in `module.json5`. Build unsigned HAP with DevEco's bundled hvigor: `bash scripts/build_hap.sh [release|debug]` (sets `DEVECO_SDK_HOME` to DevEco's `sdk`, output copied to `dist/`); signing is left to DevEco automatic signing / user. No offline bundle, reminders, push, or self-update yet. Full guide: `docs/harmony-app.md`.
- Shared UI primitives in `components/ui/` (button, card, input, tabs, dialogs, date-time-picker, share-selector). `share-selector.tsx` + `share-info-section.tsx` render the scope/shared_with UI used across domains.
- `components/menu/`:外卖式点菜交互。`menu-page.tsx` (数据加载 + 点菜/商家管理视图切换 + 弹窗编排), `ordering-view.tsx` (顾客端：左侧分类栏 + 菜品列表 + 可展开的已选菜品购物车 + 右上角菜单记录/商家管理入口), `order-records-dialog.tsx` (顾客端菜单记录列表), `merchant-panel.tsx` (商家端：菜品上传/编辑/删除/上下架 + 查看家人点的菜单，无确认/状态操作), `dish-dialog.tsx` (upload/edit dish + image), `order-create-dialog.tsx` (cart → 一键下单), `order-detail-dialog.tsx` (加菜/改数量/移除/买食材/编辑/删除；破坏性操作在 ⋯ 更多), `add-dishes-dialog.tsx`, `quantity-stepper.tsx`, `menu-constants.ts` (Chinese labels). All domain mutations emit `emitDataChange("menu")`; shopping-list generation emits `emitDataChange("shopping")`.
- Chat attachments UI: `components/chat/chat-attachments.tsx` exports `ChatAttachments` (message bubble: image thumbnails with click-to-zoom via `components/ui/image-preview.tsx`, file cards with `download`) and `PendingAttachments` (input pill row with upload spinner/remove). `lib/chat-files.ts` holds `MAX_CHAT_ATTACHMENTS` = 6, `MAX_CHAT_ATTACHMENT_BYTES` = 20MB, `formatFileSize`, image detection and the `PendingAttachment` type. `chat-input.tsx` adds the paperclip picker and paste-to-upload; `chat-container.tsx` uploads files sequentially (images compressed first with `prepareImageForUpload`), supports drag-and-drop with a centered overlay, renders attachments optimistically, aborts uploads on remove/unmount, and moves attachments from the composer into the message bubble immediately on send (on failure they are restored above the input with the draft text so the user can retry). `lib/api.ts` provides `uploadChatAttachment()` (120s timeout, abortable), `chatFileUrl()`, `chatFileDownloadUrl()`, `ChatAttachmentInfo`, and `attachment_ids` on `sendMessage`. Android WebView file downloads are handled by the `DownloadListener` in `android/app/src/main/java/com/tulipagent/app/MainActivity.java` (system `DownloadManager`; the download URL carries a `?name=` query for the original filename) — changing it requires rebuilding the APK. Assistant Markdown links that start with `/files/` are resolved through `chatFileUrl()` in `chat-message.tsx` (so they work in dev and production), and `/files/chat/generated/...` links get a `download` attribute.
- Streaming chat UI: `chat-container.tsx` sends through `streamChatMessage()` (`lib/api.ts`, POST + `fetch` ReadableStream SSE parser — `EventSource` can't send POST/Bearer) and buffers `trace`/`delta` events into animation-frame-batched state updates. `chat-thinking.tsx` renders the DeepSeek-style gray reasoning panel: expanded with a pulsing caret while `phase === "thinking"`, auto-collapsed to「已深度思考（用时 X 秒）」when the answer starts (`phase === "answering"`/`"done"`), and manually re-expandable; the user's manual toggle wins. While expanded, its internal scroll container always follows the latest text (`scrollTop = scrollHeight`); the panel body is capped at 320px. `chat-message.tsx` hides the empty answer bubble while thinking and shows a blinking caret during `answering`. History messages loaded from the API carry `reasoning`/`reasoning_ms` and render the same collapsed panel. A `demote` event moves optimistic pre-tool text from the bubble into the thinking panel.

## Key Patterns & Gotchas

- To add a new domain feature end-to-end, follow the existing template: model file → router (group-scoped CRUD using `sharing_utils`) → register in `main.py` → a dispatcher `@tool` with `action`-parameter actions in `tools.py` (register in `get_all_tools`) → `lib/api.ts` functions → components + work-hub tab → `emitDataChange` domain.
- `AGENTS.md` at the repo root predates the shopping/rentals/tasks/work-logs/memory/menu features — treat its architecture section as partially outdated (this file is the current reference).
- Chat session history is in-memory; conversation persistence goes through the `Conversation` model.
- The `calculate` tool's `eval` is intentionally allowlist-constrained — keep that guard if modifying it.
- Anniversary dates are date-only with `repeat_rule` (`yearly`/`monthly`/`none`). Lunar anniversaries store the corresponding solar date; a leap month is represented as a negative lunar month (e.g. `-6` = 闰六月). Countdown logic exists on both sides with identical rules — `frontend/src/lib/lunar-utils.ts` (`lunar-javascript`) and `backend/app/utils/lunar.py` (`lunar-python`): yearly repeats roll to the next same lunar month/day (a leap-month anniversary falls back to the regular month in years without that leap month), monthly repeats iterate lunar months including leap months and clamp to month end. `anniversary_tool` accepts `lunar_year`/`lunar_month`/`lunar_day` (`lunar_month` negative for leap months) so the agent can add lunar dates directly; its `list` output includes the next solar date, lunar label and countdown. The lunar date picker (`components/ui/date-time-picker.tsx`) also lists leap months.
- `README.md` API endpoint list is incomplete (missing work-logs, tasks, rentals, shopping, memory, menu) — check the routers directly.
