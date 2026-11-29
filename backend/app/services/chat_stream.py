"""聊天流式输出：把 LangGraph Agent 的运行过程转成前端可展示的事件。

事件类型（每条都会以 SSE `data:` JSON 发送）：
- trace:  {"type": "trace", "text": "..."}  灰色思考内容增量（模型推理 / 工具操作）
- delta:  {"type": "delta", "text": "..."}  最终答案增量
- demote: {"type": "demote"}                当前轮文本被判定为中间推理，移入思考面板

AgentStreamRunner 负责消费 `graph.astream(stream_mode=["messages", "updates"])`：
- messages 通道拿到模型逐 token 的 AIMessageChunk（含 reasoning_content）；
- updates 通道拿到每个节点完成后的完整消息（用于识别工具调用、工具结果和最终答案）。
"""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage

from ..agent.message_utils import content_to_text

# 思考过程最多保留的字符数，超出后截断，避免超长 CoT 撑大数据库和前端
MAX_REASONING_CHARS = 20000
MAX_TOOL_ARGS_CHARS = 400
MAX_TOOL_RESULT_CHARS = 800
TRACE_TRUNCATED_NOTICE = "\n\n…（思考过程过长，已截断）"

# SSE 心跳间隔（秒）。工具执行/模型推理期间没有事件时，避免代理断开连接
HEARTBEAT_INTERVAL_SECONDS = 15

FALLBACK_RESPONSE = "抱歉主人，我这次没有组织好语言，请再试一次~"


def sse_event(payload: dict[str, Any]) -> str:
    """把一条事件编码成 SSE 帧。"""
    event_type = payload.get("type", "message")
    data = json.dumps(payload, ensure_ascii=False)
    return f"event: {event_type}\ndata: {data}\n\n"


def _shorten(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _format_args(args: Any) -> str:
    try:
        rendered = json.dumps(args, ensure_ascii=False)
    except (TypeError, ValueError):
        rendered = str(args)
    return _shorten(rendered, MAX_TOOL_ARGS_CHARS)


def _format_tool_result_content(content: Any) -> str:
    text = content_to_text(content).strip()
    if not text:
        return "（无返回内容）"
    # 工具通常返回 JSON，尽量排版成多行，方便在灰色面板里阅读
    if text[0] in "[{" and len(text) <= MAX_TOOL_RESULT_CHARS * 2:
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            pass
    return _shorten(text, MAX_TOOL_RESULT_CHARS)


def format_tool_call(name: str, args: Any) -> str:
    """工具调用在思考面板中的展示文本。"""
    return f"\n\n🔧 调用工具 `{name}`\n参数：{_format_args(args)}\n"


def format_tool_result(name: str, content: Any, status: str | None = None) -> str:
    """工具结果在思考面板中的展示文本。"""
    icon = "⚠️" if status == "error" else "✅"
    label = f"`{name}` " if name else ""
    return f"\n{icon} {label}返回：{_format_tool_result_content(content)}\n"


@dataclass
class AgentStreamOutcome:
    """一次流式运行收集到的结果，用于写会话历史和数据库。"""

    response: str = ""
    reasoning: str = ""
    reasoning_ms: int | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    messages: list[BaseMessage] = field(default_factory=list)


class AgentStreamRunner:
    """消费 Agent 的流式事件，产出 trace/delta/demote 事件并收集最终结果。"""

    def __init__(self, graph, graph_input: dict[str, Any]):
        self.graph = graph
        self.graph_input = graph_input
        self.outcome = AgentStreamOutcome()
        self._reasoning_closed = False
        self._turn_text = ""
        self._started_at = time.monotonic()
        # 当前轮第一个文本 token 的时间；只有「无工具调用」的轮次才是最终答案
        self._turn_first_text_at: float | None = None
        self._answer_started_at: float | None = None

    # ------------------------------------------------------------------
    # 思考过程维护
    # ------------------------------------------------------------------
    def _append_reasoning(self, text: str) -> str:
        """把文本追加到思考过程，返回实际可发送/已记录的增量。"""
        if not text or self._reasoning_closed:
            return ""
        remaining = MAX_REASONING_CHARS - len(self.outcome.reasoning)
        if remaining <= 0:
            self._reasoning_closed = True
            return ""
        recorded = text[:remaining]
        self.outcome.reasoning += recorded
        if len(recorded) < len(text):
            self._reasoning_closed = True
            self.outcome.reasoning += TRACE_TRUNCATED_NOTICE
            return recorded + TRACE_TRUNCATED_NOTICE
        return recorded

    def _mark_turn_text(self) -> None:
        """记录当前轮第一个文本 token 的时间（用于计算思考耗时）。"""
        if self._turn_first_text_at is None:
            self._turn_first_text_at = time.monotonic()

    # ------------------------------------------------------------------
    # 事件处理
    # ------------------------------------------------------------------
    def _handle_message_chunk(self, payload: Any) -> list[dict[str, Any]]:
        """处理 messages 通道的 (AIMessageChunk, metadata)。"""
        if not isinstance(payload, (tuple, list)) or len(payload) != 2:
            return []
        chunk, metadata = payload
        # 只关心 agent 节点的模型输出；完整 AIMessage（非 chunk）由 updates 通道处理
        if not isinstance(chunk, AIMessageChunk):
            return []
        if not isinstance(metadata, dict) or metadata.get("langgraph_node") != "agent":
            return []

        events: list[dict[str, Any]] = []

        # DeepSeek 等兼容接口的思维链字段（由 llm_factory 的 ChatOpenAI 子类保留）
        reasoning = (chunk.additional_kwargs or {}).get("reasoning_content")
        if isinstance(reasoning, str) and reasoning:
            recorded = self._append_reasoning(reasoning)
            if recorded:
                events.append({"type": "trace", "text": recorded})

        text = content_to_text(chunk.content)
        if text:
            self._mark_turn_text()
            self._turn_text += text
            events.append({"type": "delta", "text": text})

        return events

    def _handle_update_event(self, payload: Any) -> list[dict[str, Any]]:
        """处理 updates 通道的 {节点名: 节点返回值}。"""
        events: list[dict[str, Any]] = []
        if not isinstance(payload, dict):
            return events

        for node, update in payload.items():
            if not isinstance(update, dict):
                continue
            messages = update.get("messages")
            if not isinstance(messages, (list, tuple)):
                continue
            if not all(isinstance(message, BaseMessage) for message in messages):
                continue

            if node == "agent":
                ai_message = next(
                    (message for message in reversed(messages) if isinstance(message, AIMessage)),
                    None,
                )
                if ai_message is None:
                    continue
                self.outcome.messages.extend(messages)
                tool_calls = list(getattr(ai_message, "tool_calls", None) or [])

                if tool_calls:
                    # 这一轮是在调用工具，之前流式显示的文本其实是中间推理
                    if self._turn_text:
                        demoted = self._turn_text
                        if (
                            self.outcome.reasoning
                            and not self.outcome.reasoning.endswith("\n")
                        ):
                            demoted = "\n\n" + demoted
                        self._append_reasoning(demoted)
                        events.append({"type": "demote"})
                        self._turn_text = ""
                    self._turn_first_text_at = None
                    for tool_call in tool_calls:
                        name = tool_call.get("name") or ""
                        args = tool_call.get("args") or {}
                        self.outcome.tool_calls.append({"name": name, "args": args})
                        recorded = self._append_reasoning(format_tool_call(name, args))
                        if recorded:
                            events.append({"type": "trace", "text": recorded})
                else:
                    # 没有工具调用的一轮就是最终回复
                    full_text = content_to_text(ai_message.content)
                    if not self._turn_text and full_text:
                        # 模型没有走增量流式（例如非流式模型），一次性补齐答案
                        if self._turn_first_text_at is None:
                            self._turn_first_text_at = time.monotonic()
                        self._turn_text = full_text
                        events.append({"type": "delta", "text": full_text})
                    # 思考耗时算到最终答案的第一个 token 为止
                    self._answer_started_at = (
                        self._turn_first_text_at or time.monotonic()
                    )
                    self.outcome.response = full_text or self._turn_text

            elif node == "tools":
                self.outcome.messages.extend(messages)
                for message in messages:
                    if not isinstance(message, ToolMessage):
                        continue
                    block = format_tool_result(
                        message.name or "",
                        message.content,
                        getattr(message, "status", None),
                    )
                    recorded = self._append_reasoning(block)
                    if recorded:
                        events.append({"type": "trace", "text": recorded})

        return events

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------
    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """迭代 Agent 事件；正常结束后 outcome 中保存完整结果。"""
        async for item in self.graph.astream(
            self.graph_input,
            stream_mode=["messages", "updates"],
        ):
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                continue
            mode, payload = item
            if mode == "messages":
                for event in self._handle_message_chunk(payload):
                    yield event
            elif mode == "updates":
                for event in self._handle_update_event(payload):
                    yield event

        if self._answer_started_at is not None:
            elapsed = self._answer_started_at - self._started_at
        else:
            elapsed = time.monotonic() - self._started_at
        self.outcome.reasoning_ms = int(max(0.0, elapsed) * 1000)


async def with_heartbeats(
    events: AsyncIterator[dict[str, Any]],
    interval: float = HEARTBEAT_INTERVAL_SECONDS,
) -> AsyncIterator[dict[str, Any] | None]:
    """在事件流中注入心跳；没有事件时 yield None，由调用方发送 SSE 注释行。

    使用独立任务消费上游事件，这样模型/工具长时间没有输出时也能按时发心跳，
    避免 Nginx 等反向代理因空闲超时断开长连接。
    """
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

    async def pump() -> None:
        try:
            async for event in events:
                await queue.put(("event", event))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 原样转交给外层生成器
            await queue.put(("error", exc))
        finally:
            await queue.put(("end", None))

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                kind, payload = await asyncio.wait_for(queue.get(), timeout=interval)
            except asyncio.TimeoutError:
                yield None
                continue

            if kind == "event":
                yield payload
            elif kind == "error":
                raise payload
            else:
                break
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task
