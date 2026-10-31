# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

TulipAgent (🌷) is a personal AI assistant designed for couples. It combines an LLM chat agent with structured data domains: schedule events, todos, express packages, anniversaries, work logs, work tasks, rental utilities (meter readings), shopping lists, and long-term memory. All UI text and agent prompts are in **Chinese** — keep new user-facing strings in Chinese.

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
```

The frontend calls the backend at `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`, `src/lib/api.ts`).

### Windows helpers / Docker

- `start.bat` / `stop.bat` — launch/kill backend (`uv run main.py`) + frontend (`npm run dev`) in separate windows.
- `docker compose up -d` — production deployment; see `docs/docker-deployment.md` for the full guide (env from `.env.production.example`).

## Architecture

### Agent (backend/app/agent/)

LangGraph two-node loop, compiled graph is a module-level singleton:

- `agent` node: builds system prompt (personality + account nickname from DB + relevance-filtered long-term memories) and calls the LLM with all tools bound.
- `tools` node (`ToolNode`): executes tool calls; edge loops back to `agent` until the LLM responds without tool calls.
- `get_agent_graph()` / `reset_agent_graph()` — singleton access; call `reset_agent_graph()` after changing LLM config at runtime.

`llm_factory.py` is a registry-pattern factory supporting `openai`, `deepseek`, `ollama`, selected by `LLM_PROVIDER` env var (DeepSeek/Ollama go through OpenAI-compatible APIs via `langchain_openai.ChatOpenAI`).

`context.py` passes caller identity to tools via `contextvars` (`current_account_id`, `current_group_id`, `current_is_admin`) — set by the chat router before invoking the graph. Every tool reads these and opens its **own** DB session via `async_session_factory` (no session injection into tools).

Tools in `tools.py` are **domain dispatchers** — one tool per domain with an `action` parameter (e.g. `schedule_tool(action="create")`), keeping the LLM tool schema small (11 tools instead of 40+). Register new dispatchers in `get_all_tools()`. Domains: schedule, todos, packages, anniversaries, work logs (same-day entries merge into a JSON array), work tasks (progress/archive), meter readings + rental summary (delegates to `services/rental_service.py`), shopping items (purchased toggle), memories (save/recall/delete — recall ranked by `memory_utils.score_memory_relevance`), plus `get_current_time` and `calculate` (uses `eval` with a character allowlist).

### Sharing & data isolation (the core pattern)

Every domain model (Event, Todo, Package, Anniversary, Task, MeterReading, ShoppingItem) carries three visibility fields:

- `scope`: `"personal"` (creator only) or `"shared"` (default).
- `shared_with`: JSON array of account IDs (targeted sharing), stored as a string.
- `group_id`: when set, item is visible to the whole group.

Resolution rule: `scope=shared` + explicit `shared_with` → `group_id=None`, visible only to the listed accounts; `scope=shared` without `shared_with` → `group_id` set (whole group); `scope=personal` → creator only.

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
- Time conventions: "today"/business-date logic uses the Shanghai timezone (`SHANGHAI_TZ` in `tools.py`); `created_at`/`updated_at` columns use UTC.

### Routers (backend/app/routers/)

Registered in `backend/app/main.py`: `auth`, `admin`, `chat`, `events`, `todos`, `packages`, `anniversaries`, `work_logs`, `rentals`, `tasks`, `llm`, `memory`, `shopping`.

- `chat.py`: `POST /api/chat/send` (REST), `GET /api/chat/welcome`, `GET /api/chat/conversations[/{id}]` (persisted via `Conversation` model). Live chat sessions are an in-memory `SessionStore` with TTL/capacity eviction — **lost on restart**. Agent failures are caught and returned as a friendly Chinese fallback reply.
- `packages.py`: Kuaidi100 tracking integration (`services/package_service.py` — carrier auto-detect via API with local regex fallback; multi-endpoint status query). `scheduler.py` runs an APScheduler `AsyncIOScheduler` (started/stopped in FastAPI lifespan) that refreshes non-delivered packages every 60 minutes.
- `rentals.py`: meter readings + monthly cost breakdown using per-unit prices from settings (`ELECTRICITY_PRICE`, `COLD_WATER_PRICE`, `HOT_WATER_PRICE`).
- `llm.py`: LLM config introspection/test/reset.

### Frontend (frontend/src/)

- `contexts/auth-context.tsx`: `AuthProvider`; token in `localStorage` (`tulip_token`); `useAuth()` exposes `isAuthenticated`, `isAdmin`, `login`, `logout`.
- `lib/api.ts`: **all** backend API calls live here as typed functions over `authFetch()`, which attaches the Bearer token and redirects to `/login` on 401. Add new API functions here.
- `lib/data-events.ts`: in-process event bus (`emitDataChange(domain)` / `useDataChangeListener(domain, cb)`) for cross-component refresh — call `emitDataChange` after any mutation so all lists of that domain refresh.
- Pages: `/` (chat + work hub with tabs for events/todos/packages/anniversaries/work-logs/tasks/rentals/shopping), `/login`, `/admin`.
- `proxy.ts`: route guard (basic; real auth enforcement is client-side via AuthContext).
- Shared UI primitives in `components/ui/` (button, card, input, tabs, dialogs, date-time-picker, share-selector). `share-selector.tsx` + `share-info-section.tsx` render the scope/shared_with UI used across domains.

## Key Patterns & Gotchas

- To add a new domain feature end-to-end, follow the existing template: model file → router (group-scoped CRUD using `sharing_utils`) → register in `main.py` → a dispatcher `@tool` with `action`-parameter actions in `tools.py` (register in `get_all_tools`) → `lib/api.ts` functions → components + work-hub tab → `emitDataChange` domain.
- `AGENTS.md` at the repo root predates the shopping/rentals/tasks/work-logs/memory features — treat its architecture section as partially outdated (this file is the current reference).
- Chat session history is in-memory; conversation persistence goes through the `Conversation` model.
- The `calculate` tool's `eval` is intentionally allowlist-constrained — keep that guard if modifying it.
- Anniversary dates are date-only with `repeat_rule` (`yearly`/`none`); frontend supports lunar dates via `lunar-javascript` (`lib/lunar-utils.ts`).
- `README.md` API endpoint list is incomplete (missing work-logs, tasks, rentals, shopping, memory) — check the routers directly.
