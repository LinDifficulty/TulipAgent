import { API_BASE } from "./api-base";

// 后端地址见 lib/api-base.ts（统一供 api.ts 与 auth-context 使用）

// 获取存储的 token
function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("tulip_token");
}

// 构建带认证的 headers
function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...extra,
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

// 统一的 fetch 封装，自动处理 401
async function authFetch(url: string, options?: RequestInit): Promise<Response> {
  const res = await fetch(url, options);
  if (res.status === 401) {
    // token 失效，清除并跳转登录
    if (typeof window !== "undefined") {
      localStorage.removeItem("tulip_token");
      window.location.href = "/login";
    }
    throw new Error("认证已过期，请重新登录");
  }
  return res;
}

export interface ChatRequest {
  message: string;
  session_id?: string;
  attachment_ids?: number[];
  /** 电话模式：回复会被实时语音播报，服务端要求模型使用口语化短句 */
  call_mode?: boolean;
  /** 电话模式情景：daily / comfort / assistant / sleep */
  call_scenario?: string;
}

export interface ChatResponse {
  response: string;
  session_id: string;
  tool_calls: Array<{ name: string; args: Record<string, unknown> }>;
}

/** 聊天附件（上传响应 / 会话历史快照共用） */
export interface ChatAttachmentInfo {
  id: number;
  filename: string;
  url: string;
  mime_type: string;
  size: number;
  kind: "image" | "file";
  description?: string | null;
}

function extractErrorDetail(err: unknown, fallback: string): string {
  const detail = (err as { detail?: unknown })?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: unknown };
    if (typeof first?.msg === "string" && first.msg) return first.msg;
  }
  return fallback;
}

/** 把后端返回的相对文件地址补全为可访问的完整地址（图片预览用） */
export function chatFileUrl(url?: string | null): string {
  if (!url) return "";
  if (/^https?:\/\//.test(url)) return url;
  return `${API_BASE}${url}`;
}

/**
 * 文件下载地址：保持同源相对路径，浏览器才会应用 <a download> 的文件名。
 * 额外附带 name 参数，供 Android WebView 的 DownloadListener 还原原始文件名。
 */
export function chatFileDownloadUrl(
  url?: string | null,
  filename?: string | null
): string {
  const base = url || "";
  if (!base) return "";
  if (!filename) return base;
  const separator = base.includes("?") ? "&" : "?";
  return `${base}${separator}name=${encodeURIComponent(filename)}`;
}

export interface EventData {
  id?: number;
  title: string;
  description?: string;
  start_time: string;
  end_time?: string;
  all_day?: boolean;
  remind_before?: number;
  repeat_rule?: string;
  scope?: string;
  shared_with?: string[];
  created_by?: string;
}

export interface TodoData {
  id?: number;
  title: string;
  description?: string;
  due_date?: string;
  priority?: "low" | "medium" | "high";
  scope?: string;
  shared_with?: string[];
  completed?: boolean;
  completed_at?: string;
  deleted?: boolean;
  created_by?: string;
}

// 聊天 API
export async function sendMessage(request: ChatRequest): Promise<ChatResponse> {
  const response = await authFetch(`${API_BASE}/api/chat/send`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(request),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "发送消息失败，请稍后再试"));
  }
  return response.json();
}

/** 流式聊天结束时服务端给出的最终结果 */
export interface ChatStreamDone {
  response: string;
  session_id: string;
  /** 推理过程（模型思考 + agent 工具调用/结果）纯文本 */
  reasoning: string;
  /** 思考耗时（毫秒） */
  reasoning_ms: number | null;
  tool_calls: Array<{ name: string; args: Record<string, unknown> }>;
}

/** 流式聊天事件回调 */
export interface ChatStreamHandlers {
  /** 服务端生成/确认会话 ID（新会话在开始时下发） */
  onSession?: (sessionId: string) => void;
  /** 追加一段灰色思考内容（推理文本或工具操作） */
  onTrace?: (text: string) => void;
  /** 追加一段最终回复文本 */
  onDelta?: (text: string) => void;
  /** 当前轮的尝试性文本被判定为中间推理，前端应移入思考面板 */
  onDemote?: () => void;
  /** 流正常结束 */
  onDone?: (result: ChatStreamDone) => void;
}

interface ChatStreamPayload {
  type?: string;
  session_id?: string;
  text?: string;
  message?: string;
  response?: string;
  reasoning?: string;
  reasoning_ms?: number | null;
  tool_calls?: Array<{ name: string; args: Record<string, unknown> }>;
}

/**
 * 以 SSE 方式发送消息并实时接收事件。
 *
 * 服务端事件（data 为 JSON）：
 * - meta:  {type, session_id}
 * - trace: {type, text}  灰色思考内容增量
 * - delta: {type, text}  答案增量
 * - demote:{type}        把当前轮已输出的文本移入思考过程
 * - done:  {type, response, session_id, reasoning, reasoning_ms, tool_calls}
 * - error: {type, message}
 *
 * 注：EventSource 不支持 POST + Bearer 头，这里用 fetch + ReadableStream 解析 SSE。
 */
export async function streamChatMessage(
  request: ChatRequest,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: { ...authHeaders(), Accept: "text/event-stream" },
    body: JSON.stringify(request),
    signal,
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    let err: unknown = {};
    try {
      err = text ? JSON.parse(text) : {};
    } catch {
      err = {};
    }
    throw new Error(extractErrorDetail(err, "发送消息失败，请稍后再试"));
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error("当前环境不支持流式回复");
  }

  const decoder = new TextDecoder();
  let buffer = "";
  let doneReceived = false;

  const dispatch = (payload: ChatStreamPayload) => {
    switch (payload.type) {
      case "meta":
        if (payload.session_id) handlers.onSession?.(payload.session_id);
        break;
      case "trace":
        if (payload.text) handlers.onTrace?.(payload.text);
        break;
      case "delta":
        if (payload.text) handlers.onDelta?.(payload.text);
        break;
      case "demote":
        handlers.onDemote?.();
        break;
      case "done":
        doneReceived = true;
        handlers.onDone?.({
          response: payload.response ?? "",
          session_id: payload.session_id ?? request.session_id ?? "",
          reasoning: payload.reasoning ?? "",
          reasoning_ms: payload.reasoning_ms ?? null,
          tool_calls: payload.tool_calls ?? [],
        });
        break;
      case "error":
        throw new Error(payload.message || "回复生成失败，请稍后再试");
      default:
        break;
    }
  };

  try {
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer = (buffer + decoder.decode(value, { stream: true })).replace(
          /\r\n/g,
          "\n"
        );

        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          for (const line of frame.split("\n")) {
            // 以 ':' 开头的是 SSE 注释/心跳，直接忽略
            if (!line.startsWith("data:")) continue;
            const data = line.slice(5).trim();
            if (!data || data === "[DONE]") continue;
            let parsed: ChatStreamPayload;
            try {
              parsed = JSON.parse(data) as ChatStreamPayload;
            } catch {
              continue;
            }
            dispatch(parsed);
          }
          boundary = buffer.indexOf("\n\n");
        }
      }
    } catch (error) {
      // 已经收到 done 后连接被对端关闭/网络抖动，不应把成功回复当成失败
      if (!doneReceived) throw error;
    }
  } finally {
    reader.releaseLock();
  }

  if (!doneReceived) {
    throw new Error("连接中断，回复没有完整返回，请重试");
  }
}

const CHAT_UPLOAD_TIMEOUT_MS = 120000;

/**
 * 上传聊天附件（图片或普通文件）。
 * 不手动设置 Content-Type，交给浏览器生成 multipart boundary。
 * 支持外部 AbortSignal（取消上传），并有 120 秒超时兜底。
 */
export async function uploadChatAttachment(
  file: File,
  signal?: AbortSignal
): Promise<ChatAttachmentInfo> {
  const formData = new FormData();
  formData.append("file", file);

  const headers: Record<string, string> = {};
  const token =
    typeof window !== "undefined" ? localStorage.getItem("tulip_token") : null;
  if (token) headers.Authorization = `Bearer ${token}`;

  const controller = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, CHAT_UPLOAD_TIMEOUT_MS);
  const forwardAbort = () => controller.abort();
  signal?.addEventListener("abort", forwardAbort);

  try {
    const response = await authFetch(`${API_BASE}/api/chat/upload`, {
      method: "POST",
      headers,
      body: formData,
      signal: controller.signal,
    }).catch((error: unknown) => {
      if (error instanceof Error && error.message === "认证已过期，请重新登录") {
        throw error;
      }
      if (timedOut) {
        throw new Error("上传超时，请检查网络后重试");
      }
      if (signal?.aborted) {
        throw new DOMException("上传已取消", "AbortError");
      }
      throw new Error("网络连接失败，请检查网络后重试");
    });

    if (!response.ok) {
      // 反向代理（如 Nginx 的 413/502）会返回 HTML，解析 JSON 会失败，
      // 这里先取文本再尝试解析，至少能带上 HTTP 状态码
      const text = await response.text().catch(() => "");
      let err: unknown = {};
      try {
        err = text ? JSON.parse(text) : {};
      } catch {
        err = {};
      }
      if (response.status === 413) {
        throw new Error("文件太大，服务器拒绝上传");
      }
      throw new Error(
        extractErrorDetail(err, `上传失败（HTTP ${response.status}）`)
      );
    }
    return response.json();
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener("abort", forwardAbort);
  }
}

export async function getWelcomeMessage(): Promise<string> {
  const response = await authFetch(`${API_BASE}/api/chat/welcome`, {
    headers: authHeaders(),
  });
  const data = await response.json();
  return data.message;
}

export interface ConversationSummary {
  session_id: string;
  started_at: string;
  last_active: string;
  message_count: number;
  preview: string;
}

export interface ConversationMessage {
  id: number;
  message: string;
  response: string;
  tool_calls: Array<{ name: string; args: Record<string, unknown> }> | null;
  created_at: string;
  attachments?: ChatAttachmentInfo[] | null;
  /** 推理过程（模型思考 + agent 工具操作） */
  reasoning?: string | null;
  /** 思考耗时（毫秒） */
  reasoning_ms?: number | null;
}

export interface ConversationData {
  session_id: string;
  messages: ConversationMessage[];
}

export async function getConversations(): Promise<ConversationSummary[]> {
  const response = await authFetch(`${API_BASE}/api/chat/conversations`, {
    headers: authHeaders(),
  });
  const data = await response.json();
  return data.conversations;
}

export async function getConversation(sessionId: string): Promise<ConversationData> {
  const response = await authFetch(`${API_BASE}/api/chat/conversations/${sessionId}`, {
    headers: authHeaders(),
  });
  return response.json();
}

// 日程 API
export async function createEvent(event: EventData): Promise<EventData> {
  const response = await authFetch(`${API_BASE}/api/events/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(event),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "创建日程失败");
  }
  return response.json();
}

export async function getEvents(params?: {
  start_date?: string;
  end_date?: string;
}): Promise<EventData[]> {
  const searchParams = new URLSearchParams();
  if (params?.start_date) searchParams.set("start_date", params.start_date);
  if (params?.end_date) searchParams.set("end_date", params.end_date);

  const response = await authFetch(`${API_BASE}/api/events/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function deleteEvent(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/events/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}

export async function updateEvent(
  id: number,
  event: Partial<EventData>
): Promise<EventData> {
  const response = await authFetch(`${API_BASE}/api/events/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(event),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新日程失败");
  }
  return response.json();
}

// 待办 API
export async function createTodo(todo: TodoData): Promise<TodoData> {
  const response = await authFetch(`${API_BASE}/api/todos/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(todo),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "创建待办失败");
  }
  return response.json();
}

export async function updateTodo(
  id: number,
  todo: Partial<TodoData>
): Promise<TodoData> {
  const response = await authFetch(`${API_BASE}/api/todos/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(todo),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新待办失败");
  }
  return response.json();
}

export async function getTodos(params?: {
  completed?: boolean;
}): Promise<TodoData[]> {
  const searchParams = new URLSearchParams();
  if (params?.completed !== undefined)
    searchParams.set("completed", String(params.completed));

  const response = await authFetch(`${API_BASE}/api/todos/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function completeTodo(id: number): Promise<TodoData> {
  const response = await authFetch(`${API_BASE}/api/todos/${id}/complete`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "完成待办失败");
  }
  return response.json();
}

export async function restoreTodo(id: number): Promise<TodoData> {
  const response = await authFetch(`${API_BASE}/api/todos/${id}/restore`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "恢复待办失败");
  }
  return response.json();
}

export async function deleteTodo(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/todos/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}

// 快递 API
export interface PackageData {
  id?: number;
  tracking_number: string;
  item_name: string;
  phone?: string | null;
  carrier_code?: string;
  carrier_name?: string;
  status?: string;
  last_update?: string;
  tracking_info?: string;
  scope?: string;
  shared_with?: string[];
  created_by?: string;
  created_at?: string;
  updated_at?: string;
}


export interface AnniversaryData {
  id?: number;
  title: string;
  description?: string;
  date: string;
  repeat_rule?: string;
  calendar_type?: string;  // solar=公历, lunar=农历
  scope?: string;
  shared_with?: string[];
  created_by?: string;
}
export interface PackageDetailData extends PackageData {
  tracking_list?: Array<{ time: string; context: string }>;
}

export async function createPackage(pkg: {
  tracking_number: string;
  item_name: string;
  scope?: string;
  shared_with?: string[];
  phone?: string;
}): Promise<PackageData> {
  const response = await authFetch(`${API_BASE}/api/packages/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(pkg),
  });
  if (!response.ok) {
    const err = await response.json();
    throw new Error(err.detail || "添加快递失败");
  }
  return response.json();
}

export async function getPackages(params?: {
  status?: string;
}): Promise<PackageData[]> {
  const searchParams = new URLSearchParams();
  if (params?.status) searchParams.set("status", params.status);

  const response = await authFetch(`${API_BASE}/api/packages/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function getPackageDetail(id: number): Promise<PackageDetailData> {
  const response = await authFetch(`${API_BASE}/api/packages/${id}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function updatePackage(
  id: number,
  data: { tracking_number?: string; item_name?: string; scope?: string; shared_with?: string[]; phone?: string }
): Promise<PackageData> {
  const response = await authFetch(`${API_BASE}/api/packages/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json();
    throw new Error(err.detail || "修改快递失败");
  }
  return response.json();
}

export async function refreshPackage(id: number): Promise<PackageData> {
  const response = await authFetch(`${API_BASE}/api/packages/${id}/refresh`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "刷新快递失败");
  }
  return response.json();
}

export async function deletePackage(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/packages/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}


// 纪念日 API
export async function createAnniversary(data: AnniversaryData): Promise<AnniversaryData> {
  const response = await authFetch(`${API_BASE}/api/anniversaries/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "创建纪念日失败");
  }
  return response.json();
}

export async function getAnniversaries(): Promise<AnniversaryData[]> {
  const response = await authFetch(`${API_BASE}/api/anniversaries/`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function updateAnniversary(id: number, data: Partial<AnniversaryData>): Promise<AnniversaryData> {
  const response = await authFetch(`${API_BASE}/api/anniversaries/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json();
    throw new Error(err.detail || "修改纪念日失败");
  }
  return response.json();
}

export async function deleteAnniversary(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/anniversaries/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}

// 工作日志 API
export interface ContentItem {
  index: number;
  content: string;
  added_at: string;
}

export interface WorkLogData {
  id: number;
  contents: ContentItem[];
  summary?: string;
  log_date: string;
  tags?: string;
  created_by: string;
  created_at: string;
  updated_at?: string;
}

export interface WeeklySummary {
  week_start: string;
  week_end: string;
  logs: WorkLogData[];
  total_count: number;
}

export interface MonthlySummary {
  year: number;
  month: number;
  month_start: string;
  month_end: string;
  logs: WorkLogData[];
  total_count: number;
}

export async function addWorkLogContent(data: {
  content: string;
  log_date?: string;
}): Promise<WorkLogData> {
  const response = await authFetch(`${API_BASE}/api/work-logs/add`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "添加工作内容失败");
  }
  return response.json();
}

export async function getWorkLogs(params?: {
  start_date?: string;
  end_date?: string;
  limit?: number;
}): Promise<WorkLogData[]> {
  const searchParams = new URLSearchParams();
  if (params?.start_date) searchParams.set("start_date", params.start_date);
  if (params?.end_date) searchParams.set("end_date", params.end_date);
  if (params?.limit) searchParams.set("limit", String(params.limit));

  const response = await authFetch(`${API_BASE}/api/work-logs/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function getWeeklySummary(weekOffset?: number): Promise<WeeklySummary> {
  const searchParams = new URLSearchParams();
  if (weekOffset !== undefined) searchParams.set("week_offset", String(weekOffset));

  const response = await authFetch(`${API_BASE}/api/work-logs/summary/weekly?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function getMonthlySummary(year?: number, month?: number): Promise<MonthlySummary> {
  const searchParams = new URLSearchParams();
  if (year) searchParams.set("year", String(year));
  if (month) searchParams.set("month", String(month));

  const response = await authFetch(`${API_BASE}/api/work-logs/summary/monthly?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function updateWorkLogContent(
  logId: number,
  contentIndex: number,
  newContent: string
): Promise<WorkLogData> {
  const response = await authFetch(
    `${API_BASE}/api/work-logs/${logId}/content/${contentIndex}`,
    {
      method: "PUT",
      headers: authHeaders(),
      body: JSON.stringify({ content_index: contentIndex, new_content: newContent }),
    }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新工作内容失败");
  }
  return response.json();
}

export async function deleteWorkLogContent(
  logId: number,
  contentIndex: number
): Promise<WorkLogData> {
  const response = await authFetch(
    `${API_BASE}/api/work-logs/${logId}/content/${contentIndex}`,
    {
      method: "DELETE",
      headers: authHeaders(),
    }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "删除工作内容失败");
  }
  return response.json();
}

export async function updateWorkLog(
  id: number,
  data: { summary?: string; tags?: string; log_date?: string }
): Promise<WorkLogData> {
  const response = await authFetch(`${API_BASE}/api/work-logs/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新工作日志失败");
  }
  return response.json();
}

export async function deleteWorkLog(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/work-logs/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}
// 租房水电 API
export interface MeterReadingData {
  id: number;
  reading_date: string;
  electricity_reading: number;
  cold_water_reading: number;
  hot_water_reading: number;
  notes?: string;
  scope?: string;
  shared_with?: string[];
  created_by: string;
  created_at: string;
  updated_at?: string;
}

export interface MonthlyUsageItem {
  year: number;
  month: number;
  electricity_usage: number;
  electricity_cost: number;
  cold_water_usage: number;
  cold_water_cost: number;
  hot_water_usage: number;
  hot_water_cost: number;
  total_cost: number;
  days_covered: number;
  days_in_month: number;
  is_estimated: boolean;
}

export interface MonthlyStatistics {
  total_months: number;
  avg_electricity_usage: number;
  avg_electricity_cost: number;
  avg_cold_water_usage: number;
  avg_cold_water_cost: number;
  avg_hot_water_usage: number;
  avg_hot_water_cost: number;
  avg_total_cost: number;
  yearly_electricity_usage: number;
  yearly_cold_water_usage: number;
  yearly_hot_water_usage: number;
  yearly_total_cost: number;
}

export interface MonthlyRentalSummary {
  months: MonthlyUsageItem[];
  config: {
    electricity_price: number;
    cold_water_price: number;
    hot_water_price: number;
  };
  statistics: MonthlyStatistics;
  estimated_month?: string;
}

export async function createMeterReading(data: {
  reading_date: string;
  electricity_reading: number;
  cold_water_reading: number;
  hot_water_reading: number;
  notes?: string;
  scope?: string;
  shared_with?: string[];
}): Promise<MeterReadingData> {
  const response = await authFetch(`${API_BASE}/api/rentals/readings`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "添加抄表记录失败");
  }
  return response.json();
}

export async function getMeterReadings(params?: {
  start_date?: string;
  end_date?: string;
  limit?: number;
}): Promise<MeterReadingData[]> {
  const searchParams = new URLSearchParams();
  if (params?.start_date) searchParams.set("start_date", params.start_date);
  if (params?.end_date) searchParams.set("end_date", params.end_date);
  if (params?.limit) searchParams.set("limit", String(params.limit));

  const response = await authFetch(`${API_BASE}/api/rentals/readings/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function updateMeterReading(
  id: number,
  data: {
    reading_date?: string;
    electricity_reading?: number;
    cold_water_reading?: number;
    hot_water_reading?: number;
    notes?: string;
  }
): Promise<MeterReadingData> {
  const response = await authFetch(`${API_BASE}/api/rentals/readings/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新抄表记录失败");
  }
  return response.json();
}

export async function deleteMeterReading(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/rentals/readings/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}

export async function getMonthlyRentalSummary(year?: number): Promise<MonthlyRentalSummary> {
  const searchParams = new URLSearchParams();
  if (year) searchParams.set("year", String(year));

  const response = await authFetch(`${API_BASE}/api/rentals/monthly-summary?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function getRentalConfig(): Promise<{
  electricity_price: number;
  cold_water_price: number;
  hot_water_price: number;
}> {
  const response = await authFetch(`${API_BASE}/api/rentals/config`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function updateRentalConfig(data: {
  electricity_price?: number;
  cold_water_price?: number;
  hot_water_price?: number;
}): Promise<{
  electricity_price: number;
  cold_water_price: number;
  hot_water_price: number;
}> {
  const response = await authFetch(`${API_BASE}/api/rentals/config`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新单价配置失败");
  }
  return response.json();
}

// 个人资料 API
export async function updateMyProfile(data: {
  nickname?: string;
  phone?: string | null;
  token?: string;
}): Promise<{ id: number; token: string; nickname: string; phone: string | null; role: string; group_id: number | null }> {
  const response = await authFetch(`${API_BASE}/api/auth/me`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新个人资料失败");
  }
  return response.json();
}

// 获取组成员
export interface GroupMember {
  id: number;
  nickname: string;
}

export async function getGroupMembers(): Promise<GroupMember[]> {
  const response = await authFetch(`${API_BASE}/api/auth/group-members`, {
    headers: authHeaders(),
  });
  return response.json();
}

// 工作任务 API
export interface TaskData {
  id: number;
  content: string;
  start_date: string;
  end_date?: string | null;
  priority: string;
  progress: number;
  archived: boolean;
  scope: string;
  shared_with?: string[];
  created_by: string;
  group_id?: number | null;
  created_at: string;
  updated_at?: string | null;
}

export async function createTask(data: {
  content: string;
  start_date?: string;
  end_date?: string | null;
  priority?: string;
  progress?: number;
  scope?: string;
  shared_with?: string[];
}): Promise<TaskData> {
  const response = await authFetch(`${API_BASE}/api/tasks/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "创建工作任务失败");
  }
  return response.json();
}

export async function getTasks(params?: {
  priority?: string;
  archived?: boolean;
  limit?: number;
}): Promise<TaskData[]> {
  const searchParams = new URLSearchParams();
  if (params?.priority) searchParams.set("priority", params.priority);
  if (params?.archived) searchParams.set("archived", "true");
  if (params?.limit) searchParams.set("limit", String(params.limit));

  const response = await authFetch(`${API_BASE}/api/tasks/?${searchParams}`, {
    headers: authHeaders(),
  });
  return response.json();
}

export async function updateTask(
  id: number,
  data: {
    content?: string;
    start_date?: string;
    end_date?: string | null;
    priority?: string;
    progress?: number;
    scope?: string;
    shared_with?: string[];
  }
): Promise<TaskData> {
  const response = await authFetch(`${API_BASE}/api/tasks/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新工作任务失败");
  }
  return response.json();
}

export async function deleteTask(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/tasks/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}

export async function archiveTask(id: number): Promise<TaskData> {
  const response = await authFetch(`${API_BASE}/api/tasks/${id}/archive`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "归档工作任务失败");
  }
  return response.json();
}

export async function restoreTask(id: number): Promise<TaskData> {
  const response = await authFetch(`${API_BASE}/api/tasks/${id}/restore`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "恢复工作任务失败");
  }
  return response.json();
}

// 管理后台 API
export interface AdminAccount {
  id: number;
  token: string;
  nickname: string;
  phone: string | null;
  role: string;
  group_id: number | null;
  is_active: boolean;
  created_at: string;
}

export interface AdminGroup {
  id: number;
  name: string;
  description: string | null;
  created_at: string;
}

export async function adminListAccounts(): Promise<AdminAccount[]> {
  const res = await authFetch(`${API_BASE}/api/admin/accounts`, {
    headers: authHeaders(),
  });
  return res.json();
}

export async function adminCreateAccount(data: {
  token: string;
  nickname: string;
  phone?: string | null;
  role?: string;
  group_id?: number | null;
}): Promise<AdminAccount> {
  const res = await authFetch(`${API_BASE}/api/admin/accounts`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "创建账号失败");
  }
  return res.json();
}

export async function adminUpdateAccount(
  id: number,
  data: {
    token?: string;
    nickname?: string;
    phone?: string | null;
    role?: string;
    group_id?: number | null;
    is_active?: boolean;
  }
): Promise<AdminAccount> {
  const res = await authFetch(`${API_BASE}/api/admin/accounts/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "更新账号失败");
  }
  return res.json();
}

export async function adminDeleteAccount(id: number): Promise<void> {
  const res = await authFetch(`${API_BASE}/api/admin/accounts/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "删除账号失败");
  }
}

export async function adminListGroups(): Promise<AdminGroup[]> {
  const res = await authFetch(`${API_BASE}/api/admin/groups`, {
    headers: authHeaders(),
  });
  return res.json();
}

export async function adminCreateGroup(data: {
  name: string;
  description?: string;
}): Promise<AdminGroup> {
  const res = await authFetch(`${API_BASE}/api/admin/groups`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "创建用户组失败");
  }
  return res.json();
}

export async function adminUpdateGroup(
  id: number,
  data: { name?: string; description?: string }
): Promise<AdminGroup> {
  const res = await authFetch(`${API_BASE}/api/admin/groups/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "更新用户组失败");
  }
  return res.json();
}

export async function adminDeleteGroup(id: number): Promise<void> {
  const res = await authFetch(`${API_BASE}/api/admin/groups/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "删除用户组失败");
  }
}

// 用户组成员管理
export interface GroupMember {
  id: number;
  token: string;
  nickname: string;
  role: string;
  is_active: boolean;
}

export async function adminListGroupMembers(groupId: number): Promise<GroupMember[]> {
  const res = await authFetch(`${API_BASE}/api/admin/groups/${groupId}/members`, {
    headers: authHeaders(),
  });
  return res.json();
}

export async function adminAddGroupMember(
  groupId: number,
  accountId: number
): Promise<GroupMember> {
  const res = await authFetch(`${API_BASE}/api/admin/groups/${groupId}/members`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ account_id: accountId }),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "添加成员失败");
  }
  return res.json();
}

export async function adminRemoveGroupMember(
  groupId: number,
  accountId: number
): Promise<void> {
  const res = await authFetch(
    `${API_BASE}/api/admin/groups/${groupId}/members/${accountId}`,
    {
      method: "DELETE",
      headers: authHeaders(),
    }
  );
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "移除成员失败");
  }
}

// 购物清单 API
export interface ShoppingItemData {
  id: number;
  name: string;
  notes?: string | null;
  category: string;       // online=网购, offline=线下
  purchased: boolean;
  scope: string;          // personal/shared
  shared_with?: string[];
  created_by: string;
  group_id?: number | null;
  created_at: string;
  updated_at?: string | null;
}

export async function createShoppingItem(data: {
  name: string;
  notes?: string;
  category?: string;
  scope?: string;
  shared_with?: string[];
}): Promise<ShoppingItemData> {
  const response = await authFetch(`${API_BASE}/api/shopping/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "创建购物清单项失败");
  }
  return response.json();
}

export async function getShoppingItems(params?: {
  category?: string;
  purchased?: boolean;
}): Promise<ShoppingItemData[]> {
  const searchParams = new URLSearchParams();
  if (params?.category) searchParams.set("category", params.category);
  if (params?.purchased !== undefined)
    searchParams.set("purchased", String(params.purchased));

  const response = await authFetch(
    `${API_BASE}/api/shopping/?${searchParams}`,
    { headers: authHeaders() }
  );
  return response.json();
}

export async function updateShoppingItem(
  id: number,
  data: {
    name?: string;
    notes?: string;
    category?: string;
    purchased?: boolean;
    scope?: string;
    shared_with?: string[];
  }
): Promise<ShoppingItemData> {
  const response = await authFetch(`${API_BASE}/api/shopping/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "更新购物清单项失败");
  }
  return response.json();
}

export async function toggleShoppingItemPurchased(
  id: number
): Promise<ShoppingItemData> {
  const response = await authFetch(`${API_BASE}/api/shopping/${id}/purchase`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "切换购买状态失败");
  }
  return response.json();
}

export async function deleteShoppingItem(id: number): Promise<void> {
  await authFetch(`${API_BASE}/api/shopping/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
}

// ==================== 家庭小馆 API ====================

function menuApiError(err: unknown, fallback: string): string {
  const detail = (err as { detail?: unknown })?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: unknown };
    if (typeof first?.msg === "string") return first.msg;
  }
  return fallback;
}

/** 把后端返回的相对图片地址补全为可访问的完整地址 */
export function menuFileUrl(url?: string | null): string {
  return chatFileUrl(url);
}

export interface DishIngredient {
  name: string;
  amount?: string | null;
}

export interface DishData {
  id: number;
  name: string;
  category: string;
  description?: string | null;
  image_url?: string | null;
  ingredients: DishIngredient[];
  tags: string[];
  available: boolean;
  /** 上传者，仅作记录；菜品按家庭组共享，任何家庭成员都能管理 */
  created_by: string;
  group_id?: number | null;
  created_at: string;
  updated_at?: string | null;
}

export interface DishInput {
  name: string;
  category?: string;
  description?: string | null;
  image_url?: string | null;
  ingredients?: DishIngredient[];
  tags?: string[];
  available?: boolean;
}

export interface DishUpdateInput {
  name?: string;
  category?: string;
  description?: string | null;
  image_url?: string | null;
  ingredients?: DishIngredient[];
  tags?: string[];
  available?: boolean;
}

export async function getDishes(params?: {
  category?: string;
  keyword?: string;
  available?: boolean;
}): Promise<DishData[]> {
  const searchParams = new URLSearchParams();
  if (params?.category) searchParams.set("category", params.category);
  if (params?.keyword) searchParams.set("keyword", params.keyword);
  if (params?.available !== undefined)
    searchParams.set("available", String(params.available));

  const response = await authFetch(`${API_BASE}/api/menu/dishes?${searchParams}`, {
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "加载菜单库失败"));
  }
  return response.json();
}

export async function createDish(data: DishInput): Promise<DishData> {
  const response = await authFetch(`${API_BASE}/api/menu/dishes`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "添加菜品失败"));
  }
  return response.json();
}

export async function updateDish(
  id: number,
  data: DishUpdateInput
): Promise<DishData> {
  const response = await authFetch(`${API_BASE}/api/menu/dishes/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "更新菜品失败"));
  }
  return response.json();
}

export async function deleteDish(id: number): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/menu/dishes/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "删除菜品失败"));
  }
}

/** 上传菜品图片，返回相对地址（用 menuFileUrl 补全） */
export async function uploadMenuImage(
  file: File
): Promise<{ url: string; filename: string }> {
  const formData = new FormData();
  formData.append("file", file);

  const headers: Record<string, string> = {};
  const token =
    typeof window !== "undefined" ? localStorage.getItem("tulip_token") : null;
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await authFetch(`${API_BASE}/api/menu/upload`, {
    method: "POST",
    headers,
    body: formData,
  }).catch((error: unknown) => {
    if (error instanceof Error && error.message === "认证已过期，请重新登录") {
      throw error;
    }
    throw new Error("网络连接失败，请检查网络后重试");
  });
  if (!response.ok) {
    if (response.status === 413) {
      throw new Error("图片太大，服务器拒绝上传，请换一张图片");
    }
    // 反向代理（如 Nginx 的 413/502）会返回 HTML，解析 JSON 会失败，
    // 这里先取文本再尝试解析，至少能带上 HTTP 状态码
    const text = await response.text().catch(() => "");
    let err: unknown = {};
    try {
      err = text ? JSON.parse(text) : {};
    } catch {
      err = {};
    }
    throw new Error(menuApiError(err, `上传图片失败（HTTP ${response.status}）`));
  }
  return response.json();
}

export interface MenuOrderItemData {
  id: number;
  dish_id?: number | null;
  dish_name: string;
  image_url?: string | null;
  category: string;
  ingredients: DishIngredient[];
  quantity: number;
  notes?: string | null;
  created_by: string;
  created_at: string;
}

export interface MenuOrderData {
  id: number;
  title: string;
  notes?: string | null;
  items: MenuOrderItemData[];
  dish_count: number;
  item_count: number;
  scope: string;
  shared_with?: string[];
  created_by: string;
  group_id?: number | null;
  created_at: string;
  updated_at?: string | null;
}

export interface MenuOrderItemInput {
  dish_id?: number;
  dish_name?: string;
  quantity?: number;
  notes?: string | null;
}

export interface MenuOrderInput {
  title?: string;
  notes?: string | null;
  items: MenuOrderItemInput[];
  scope?: string;
  shared_with?: string[];
}

export interface MenuOrderUpdateInput {
  title?: string;
  notes?: string | null;
  scope?: string;
  shared_with?: string[] | null;
}

export interface MenuShoppingResult {
  created: number;
  skipped_existing: number;
  items_without_ingredients: number;
  items: ShoppingItemData[];
}

export async function getMenuOrders(params?: {
  limit?: number;
}): Promise<MenuOrderData[]> {
  const searchParams = new URLSearchParams();
  if (params?.limit) searchParams.set("limit", String(params.limit));

  const response = await authFetch(`${API_BASE}/api/menu/orders?${searchParams}`, {
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "加载菜单记录失败"));
  }
  return response.json();
}

export async function createMenuOrder(
  data: MenuOrderInput
): Promise<MenuOrderData> {
  const response = await authFetch(`${API_BASE}/api/menu/orders`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "生成菜单失败"));
  }
  return response.json();
}

export async function getMenuOrder(id: number): Promise<MenuOrderData> {
  const response = await authFetch(`${API_BASE}/api/menu/orders/${id}`, {
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "加载菜单失败"));
  }
  return response.json();
}

export async function updateMenuOrder(
  id: number,
  data: MenuOrderUpdateInput
): Promise<MenuOrderData> {
  const response = await authFetch(`${API_BASE}/api/menu/orders/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "更新菜单失败"));
  }
  return response.json();
}

export async function deleteMenuOrder(id: number): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/menu/orders/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "删除菜单失败"));
  }
}

export async function addMenuOrderItems(
  orderId: number,
  items: MenuOrderItemInput[]
): Promise<MenuOrderData> {
  const response = await authFetch(
    `${API_BASE}/api/menu/orders/${orderId}/items`,
    {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ items }),
    }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "加菜失败"));
  }
  return response.json();
}

export async function updateMenuOrderItem(
  orderId: number,
  itemId: number,
  data: { quantity?: number; notes?: string | null }
): Promise<MenuOrderData> {
  const response = await authFetch(
    `${API_BASE}/api/menu/orders/${orderId}/items/${itemId}`,
    {
      method: "PUT",
      headers: authHeaders(),
      body: JSON.stringify(data),
    }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "修改菜品失败"));
  }
  return response.json();
}

export async function deleteMenuOrderItem(
  orderId: number,
  itemId: number
): Promise<MenuOrderData> {
  const response = await authFetch(
    `${API_BASE}/api/menu/orders/${orderId}/items/${itemId}`,
    {
      method: "DELETE",
      headers: authHeaders(),
    }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "删除菜品失败"));
  }
  return response.json();
}

export async function generateMenuShoppingList(
  orderId: number
): Promise<MenuShoppingResult> {
  const response = await authFetch(
    `${API_BASE}/api/menu/orders/${orderId}/shopping-list`,
    {
      method: "POST",
      headers: authHeaders(),
    }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "生成购物清单失败"));
  }
  return response.json();
}

/** 应用自更新信息（GET /api/app/update） */
export interface AppUpdateInfo {
  has_update: boolean;
  version_code: number;
  version_name: string;
  apk_url: string | null;
  sha256: string | null;
  size: number | null;
  changelog: string[];
  force: boolean;
}

/** 检查是否发布了新的 Android 安装包（无需登录） */
export async function checkAppUpdate(
  versionCode: number,
  platform = "android"
): Promise<AppUpdateInfo> {
  const response = await fetch(
    `${API_BASE}/api/app/update?platform=${encodeURIComponent(
      platform
    )}&version_code=${versionCode}`,
    { cache: "no-store" }
  );
  if (!response.ok) {
    throw new Error("检查更新失败");
  }
  return response.json();
}

/** 工作台模块偏好（顺序 + 显隐），持久化在数据库中 */
export interface WorkbenchModulePreference {
  key: string;
  visible: boolean;
}

/** 读取当前账号的工作台模块偏好；从未保存过时返回 null（区别于已保存的空数组） */
export async function getWorkbenchPreferences(): Promise<
  WorkbenchModulePreference[] | null
> {
  const response = await authFetch(`${API_BASE}/api/workbench/preferences`, {
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "加载工作台设置失败"));
  }
  const data: unknown = await response.json().catch(() => null);
  if (!data || typeof data !== "object" || !("modules" in data)) {
    throw new Error("加载工作台设置失败");
  }
  const modules = (data as { modules?: unknown }).modules;
  if (modules === null) return null;
  if (!Array.isArray(modules)) {
    throw new Error("加载工作台设置失败");
  }
  return modules as WorkbenchModulePreference[];
}

/** 保存当前账号的工作台模块偏好（整组覆盖），返回后端保存后的顺序 */
export async function saveWorkbenchPreferences(
  modules: WorkbenchModulePreference[]
): Promise<WorkbenchModulePreference[]> {
  const response = await authFetch(`${API_BASE}/api/workbench/preferences`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify({ modules }),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "保存工作台设置失败"));
  }
  const data = await response.json().catch(() => null);
  return Array.isArray(data?.modules) ? data.modules : [];
}

// ==================== 消息通知 API ====================

/** 通知点击后的跳转信息 */
export interface NotificationLink {
  tab?: string;
  module?: string;
  session_id?: string;
  dialog?: string;
}

export interface NotificationData {
  id: number;
  kind: string;
  title: string;
  body?: string | null;
  link?: NotificationLink | null;
  read: boolean;
  read_at?: string | null;
  created_at: string;
}

export async function getNotifications(params?: {
  unread_only?: boolean;
  limit?: number;
}): Promise<NotificationData[]> {
  const searchParams = new URLSearchParams();
  if (params?.unread_only) searchParams.set("unread_only", "true");
  if (params?.limit) searchParams.set("limit", String(params.limit));
  const query = searchParams.toString();
  const response = await authFetch(
    `${API_BASE}/api/notifications/${query ? `?${query}` : ""}`,
    { headers: authHeaders() }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "加载消息通知失败"));
  }
  return response.json();
}

export async function getUnreadNotificationCount(): Promise<number> {
  const response = await authFetch(`${API_BASE}/api/notifications/unread-count`, {
    headers: authHeaders(),
  });
  if (!response.ok) throw new Error("获取未读通知数量失败");
  const data = await response.json();
  return Number(data?.count) || 0;
}

export async function markNotificationRead(id: number): Promise<NotificationData> {
  const response = await authFetch(`${API_BASE}/api/notifications/${id}/read`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "标记已读失败"));
  }
  return response.json();
}

export async function markAllNotificationsRead(): Promise<number> {
  const response = await authFetch(`${API_BASE}/api/notifications/read-all`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (!response.ok) throw new Error("全部已读失败");
  const data = await response.json();
  return Number(data?.updated) || 0;
}

export async function clearReadNotifications(): Promise<number> {
  const response = await authFetch(`${API_BASE}/api/notifications/read`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) throw new Error("清空已读通知失败");
  const data = await response.json();
  return Number(data?.deleted) || 0;
}

export async function deleteNotification(id: number): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/notifications/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) throw new Error("删除通知失败");
}

// ==================== 语音 API（DeepSeek ASR / TTS） ====================

export interface VoiceStatus {
  enabled: boolean;
  asr: boolean;
  tts: boolean;
  voice_id: string;
  max_audio_seconds?: number;
}

export async function getVoiceStatus(): Promise<VoiceStatus> {
  const response = await authFetch(`${API_BASE}/api/voice/status`, {
    headers: authHeaders(),
  });
  if (!response.ok) throw new Error("获取语音状态失败");
  return response.json();
}

const VOICE_TRANSCRIBE_TIMEOUT_MS = 60000;

/** 上传录音（16k 单声道 WAV）并转成文字 */
export async function transcribeVoice(
  blob: Blob,
  signal?: AbortSignal
): Promise<{ text: string; duration_ms: number }> {
  const formData = new FormData();
  formData.append("file", blob, "voice.wav");

  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const controller = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, VOICE_TRANSCRIBE_TIMEOUT_MS);
  const forwardAbort = () => controller.abort();
  signal?.addEventListener("abort", forwardAbort);

  try {
    const response = await authFetch(`${API_BASE}/api/voice/transcribe`, {
      method: "POST",
      headers,
      body: formData,
      signal: controller.signal,
    }).catch((error: unknown) => {
      if (error instanceof Error && error.message === "认证已过期，请重新登录") {
        throw error;
      }
      if (timedOut) throw new Error("语音识别超时，请检查网络后重试");
      if (signal?.aborted) throw new DOMException("已取消", "AbortError");
      throw new Error("网络连接失败，请检查网络后重试");
    });

    if (!response.ok) {
      const text = await response.text().catch(() => "");
      let err: unknown = {};
      try {
        err = text ? JSON.parse(text) : {};
      } catch {
        err = {};
      }
      throw new Error(
        extractErrorDetail(err, `语音识别失败（HTTP ${response.status}）`)
      );
    }
    return response.json();
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener("abort", forwardAbort);
  }
}

/** 把文字合成语音，返回 WAV 音频 Blob */
export async function synthesizeVoice(
  text: string,
  voiceId?: string
): Promise<Blob> {
  const response = await authFetch(`${API_BASE}/api/voice/tts`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ text, ...(voiceId ? { voice_id: voiceId } : {}) }),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "语音合成失败，请稍后再试"));
  }
  return response.blob();
}

export interface VoiceTtsFinishEvent {
  code: string;
  message: string;
}

export interface VoiceTtsStreamHandlers {
  /** 服务端转发的 24kHz / 16-bit / 单声道 PCM 原始音频帧 */
  onAudio?: (pcm: ArrayBuffer) => void;
  /** 上游合成完成（code === "success" 表示正常结束） */
  onFinish?: (result: VoiceTtsFinishEvent) => void;
  /** 连接或合成失败（同一次连接只会回调一次） */
  onError?: (message: string) => void;
}

export interface VoiceTtsStream {
  /** 追加一段待朗读文字（可与 AI 流式输出同步发送） */
  sendText(text: string): void;
  /** 告知服务端本轮文字结束，等待剩余音频与 finish 事件 */
  finishText(): void;
  /** 立即关闭连接（打断/挂断） */
  close(): void;
  readonly closed: boolean;
}

function resolveVoiceTtsWsUrl(): string {
  const origin =
    typeof window !== "undefined" ? window.location.origin : "http://localhost:8000";
  const configured = (API_BASE || "").trim();
  const base =
    configured && /^https?:\/\//i.test(configured)
      ? configured
      : configured.startsWith("/")
        ? `${origin}${configured}`
        : origin;
  const wsBase = base
    .replace(/\/+$/, "")
    .replace(/^http:/i, "ws:")
    .replace(/^https:/i, "wss:");
  return `${wsBase}/api/voice/tts/ws`;
}

/**
 * 建立电话模式流式 TTS 连接（浏览器 WebSocket ↔ 后端代理 ↔ DeepSeek TTS WebSocket）。
 * 连接建立后的第一条消息携带登录 token 完成鉴权；发送的文字分段会被实时合成，
 * 音频以 PCM 帧回调给调用方边收边播。
 */
export function createVoiceTtsStream(
  voiceId: string | undefined,
  handlers: VoiceTtsStreamHandlers
): VoiceTtsStream {
  const WS_CTOR = typeof window !== "undefined" ? window.WebSocket : undefined;
  if (!WS_CTOR) throw new Error("当前环境不支持流式语音");

  const ws = new WS_CTOR(resolveVoiceTtsWsUrl());
  ws.binaryType = "arraybuffer";

  let opened = false;
  let closed = false;
  let finished = false;
  let errored = false;
  const pending: string[] = [];

  const flush = () => {
    if (!opened || closed) return;
    while (pending.length > 0) {
      const payload = pending.shift();
      if (payload === undefined) break;
      try {
        ws.send(payload);
      } catch {
        // 连接已断开，交给 onclose/onerror 处理
      }
    }
  };

  const emitError = (message: string) => {
    if (errored || finished) return;
    errored = true;
    handlers.onError?.(message);
  };

  ws.onopen = () => {
    opened = true;
    try {
      ws.send(
        JSON.stringify({
          token: getToken() || "",
          ...(voiceId ? { voice_id: voiceId } : {}),
        })
      );
    } catch {
      emitError("语音合成连接失败，请稍后再试");
      return;
    }
    flush();
  };

  ws.onmessage = (event: MessageEvent) => {
    if (closed) return;
    if (event.data instanceof ArrayBuffer) {
      handlers.onAudio?.(event.data);
      return;
    }
    if (typeof event.data === "string") {
      let data: unknown;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      if (!data || typeof data !== "object") return;
      const payload = data as { event?: string; code?: string; message?: string };
      if (payload.event === "finish") {
        finished = true;
        closed = true;
        handlers.onFinish?.({
          code: String(payload.code || "success"),
          message: String(payload.message || ""),
        });
      } else if (payload.event === "error") {
        emitError(String(payload.message || "语音合成失败，请稍后再试"));
      }
    }
  };

  ws.onerror = () => {
    emitError("语音合成连接失败，请稍后再试");
  };

  ws.onclose = () => {
    if (!finished && !closed) {
      emitError("语音合成连接已断开，请稍后再试");
    }
    closed = true;
  };

  const send = (payload: unknown) => {
    if (closed) return;
    const text = JSON.stringify(payload);
    if (!opened) {
      pending.push(text);
      return;
    }
    try {
      ws.send(text);
    } catch {
      emitError("语音合成连接已断开，请稍后再试");
    }
  };

  return {
    sendText(text: string) {
      if (!text) return;
      send({ event: "text", text });
    },
    finishText() {
      send({ event: "finish_text" });
    },
    close() {
      if (closed) return;
      closed = true;
      pending.length = 0;
      try {
        ws.close();
      } catch {
        // 忽略关闭异常
      }
    },
    get closed() {
      return closed;
    },
  };
}

// ==================== 家庭小馆：今天吃什么推荐 ====================

export interface MenuRecommendationItem {
  dish: DishData;
  slot: string;
  slot_label: string;
  reason: string;
  recent?: boolean;
  excluded?: boolean;
  overlap?: boolean;
}

export interface MenuRecommendationResult {
  items: MenuRecommendationItem[];
  count: number;
  attempt: number;
  limited: boolean;
  fallback: boolean;
  message?: string | null;
}

export async function getMenuRecommendation(params?: {
  count?: number;
  attempt?: number;
  excludeIds?: number[];
}): Promise<MenuRecommendationResult> {
  const searchParams = new URLSearchParams();
  if (params?.count) searchParams.set("count", String(params.count));
  if (params?.attempt) searchParams.set("attempt", String(params.attempt));
  if (params?.excludeIds && params.excludeIds.length > 0) {
    searchParams.set("exclude_ids", params.excludeIds.join(","));
  }
  const query = searchParams.toString();
  const response = await authFetch(
    `${API_BASE}/api/menu/recommend${query ? `?${query}` : ""}`,
    { headers: authHeaders() }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(menuApiError(err, "获取推荐失败"));
  }
  return response.json();
}

// ==================== 愿望 / 礼物清单 API（默认不共享，可选指定共享） ====================

export interface WishItemData {
  id: number;
  title: string;
  description?: string | null;
  url?: string | null;
  price?: number | null;
  category: string; // wish=心愿, gift=礼物
  status: string; // wanted=想要, planned=已准备, received=已实现
  scope: string; // personal=不共享（仅自己可见）, shared=指定共享
  shared_with: string[];
  created_by: string;
  created_at: string;
  updated_at?: string | null;
}

export interface WishInput {
  title: string;
  description?: string | null;
  url?: string | null;
  price?: number | null;
  category?: string;
  status?: string;
  scope?: string;
  shared_with?: string[];
}

export async function getWishes(params?: {
  status?: string;
  category?: string;
}): Promise<WishItemData[]> {
  const searchParams = new URLSearchParams();
  if (params?.status) searchParams.set("status", params.status);
  if (params?.category) searchParams.set("category", params.category);
  const query = searchParams.toString();
  const response = await authFetch(
    `${API_BASE}/api/wishes/${query ? `?${query}` : ""}`,
    { headers: authHeaders() }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "加载愿望清单失败"));
  }
  return response.json();
}

export async function createWish(data: WishInput): Promise<WishItemData> {
  const response = await authFetch(`${API_BASE}/api/wishes/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "创建愿望失败"));
  }
  return response.json();
}

export async function updateWish(
  id: number,
  data: Partial<WishInput>
): Promise<WishItemData> {
  const response = await authFetch(`${API_BASE}/api/wishes/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "更新愿望失败"));
  }
  return response.json();
}

export async function updateWishStatus(
  id: number,
  status: string
): Promise<WishItemData> {
  const response = await authFetch(`${API_BASE}/api/wishes/${id}/status`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ status }),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "更新状态失败"));
  }
  return response.json();
}

export async function deleteWish(id: number): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/wishes/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "删除愿望失败"));
  }
}

// ==================== 全局搜索 API ====================

export interface SearchResultItem {
  id: number;
  title: string;
  subtitle?: string | null;
  snippet?: string | null;
  link?: NotificationLink | null;
}

export interface SearchResultGroup {
  domain: string;
  label: string;
  items: SearchResultItem[];
  has_more: boolean;
}

export interface SearchResponse {
  query: string;
  groups: SearchResultGroup[];
}

export async function globalSearch(
  query: string,
  limit = 5,
  signal?: AbortSignal
): Promise<SearchResponse> {
  const searchParams = new URLSearchParams({ q: query, limit: String(limit) });
  const response = await authFetch(
    `${API_BASE}/api/search?${searchParams.toString()}`,
    { headers: authHeaders(), signal }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "搜索失败，请稍后再试"));
  }
  return response.json();
}

// ==================== 长期记忆 API ====================

export type MemoryCategory = "user_fact" | "important_date" | "decision" | "habit";

export interface MemoryData {
  id: number;
  content: string;
  category: MemoryCategory;
  keywords?: string | null;
  account_id: number;
  created_at: string;
  last_used_at?: string | null;
}

export async function getMemories(params?: {
  category?: string;
  q?: string;
}): Promise<MemoryData[]> {
  const searchParams = new URLSearchParams();
  if (params?.category) searchParams.set("category", params.category);
  if (params?.q) searchParams.set("q", params.q);
  const query = searchParams.toString();
  const response = await authFetch(
    `${API_BASE}/api/memories/${query ? `?${query}` : ""}`,
    { headers: authHeaders() }
  );
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "加载长期记忆失败"));
  }
  return response.json();
}

export async function createMemory(data: {
  content: string;
  category?: MemoryCategory;
  keywords?: string | null;
}): Promise<MemoryData> {
  const response = await authFetch(`${API_BASE}/api/memories/`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "保存记忆失败"));
  }
  return response.json();
}

export async function updateMemory(
  id: number,
  data: {
    content?: string;
    category?: MemoryCategory;
    keywords?: string | null;
  }
): Promise<MemoryData> {
  const response = await authFetch(`${API_BASE}/api/memories/${id}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "更新记忆失败"));
  }
  return response.json();
}

export async function deleteMemory(id: number): Promise<void> {
  const response = await authFetch(`${API_BASE}/api/memories/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(extractErrorDetail(err, "删除记忆失败"));
  }
}

// ==================== 离线快照 API ====================

export interface OfflineSnapshotEvent {
  id: number;
  title: string;
  start_time: string;
  end_time?: string | null;
  all_day: boolean;
}

export interface OfflineSnapshot {
  generated_at: string;
  account_nickname: string;
  events: OfflineSnapshotEvent[];
  todos: Array<{ id: number; title: string; due_date?: string | null; priority: string }>;
  anniversaries: Array<{
    id: number;
    title: string;
    date: string;
    days_until: number;
    countdown_label: string;
    label?: string | null;
  }>;
  tasks: Array<{
    id: number;
    content: string;
    priority: string;
    progress: number;
    end_date?: string | null;
  }>;
  shopping: Array<{ id: number; name: string; category: string }>;
  wishes: Array<{
    id: number;
    title: string;
    category: string;
    status: string;
    price?: number | null;
  }>;
  dishes: Array<{ id: number; name: string; category: string }>;
  notifications: Array<{
    id: number;
    kind: string;
    title: string;
    body?: string | null;
    link?: NotificationLink | null;
    created_at?: string | null;
  }>;
  memories: Array<{ id: number; content: string; category: string }>;
}

export async function getOfflineSnapshot(
  signal?: AbortSignal
): Promise<OfflineSnapshot> {
  const response = await authFetch(`${API_BASE}/api/offline/snapshot`, {
    headers: authHeaders(),
    signal,
  });
  if (!response.ok) throw new Error("同步离线快照失败");
  return response.json();
}
