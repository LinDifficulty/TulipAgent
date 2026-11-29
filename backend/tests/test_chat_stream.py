"""聊天流式输出测试"""
import json

import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from backend.app.services.chat_stream import (
    AgentStreamRunner,
    format_tool_call,
    sse_event,
    with_heartbeats,
)


class FakeStreamingGraph:
    """按预设事件序列模拟 compiled graph.astream"""

    def __init__(self, events):
        self.events = events
        self.calls = []

    async def astream(self, graph_input, stream_mode=None):
        self.calls.append({"input": graph_input, "stream_mode": stream_mode})
        for event in self.events:
            yield event


def _chunk(content="", *, message_id="chunk-1", **kwargs):
    return AIMessageChunk(content=content, id=message_id, **kwargs)


async def _collect(runner: AgentStreamRunner):
    return [event async for event in runner.events()]


@pytest.mark.asyncio
async def test_runner_streams_answer_and_tool_trace():
    tool_message = ToolMessage(
        content='[{"id": 1, "title": "开会"}]',
        name="schedule_tool",
        tool_call_id="call_1",
    )
    final_ai = AIMessage(content="明天没有安排", id="ai-2")
    events = [
        # 第一轮：模型先输出一句话，再决定调用工具
        ("messages", (_chunk("我先查一下日程", message_id="call-1"), {"langgraph_node": "agent"})),
        ("updates", {"agent": {"messages": [AIMessage(
            content="我先查一下日程",
            id="ai-1",
            tool_calls=[{
                "name": "schedule_tool",
                "args": {"action": "list"},
                "id": "call_1",
                "type": "tool_call",
            }],
        )]}}),
        # tools 节点：messages 通道也会出现完整 ToolMessage，应被忽略；以 updates 为准
        ("messages", (tool_message, {"langgraph_node": "tools"})),
        ("updates", {"tools": {"messages": [tool_message]}}),
        # 第二轮：最终回复
        ("messages", (_chunk("明天", message_id="call-2"), {"langgraph_node": "agent"})),
        ("messages", (_chunk("没有安排", message_id="call-2"), {"langgraph_node": "agent"})),
        ("updates", {"agent": {"messages": [final_ai]}}),
    ]
    graph = FakeStreamingGraph(events)
    runner = AgentStreamRunner(graph, {"messages": []})

    emitted = await _collect(runner)

    assert graph.calls[0]["stream_mode"] == ["messages", "updates"]
    assert emitted[0] == {"type": "delta", "text": "我先查一下日程"}
    assert {"type": "demote"} in emitted
    trace_text = "".join(e["text"] for e in emitted if e["type"] == "trace")
    assert "🔧 调用工具 `schedule_tool`" in trace_text
    assert "参数：{\"action\": \"list\"}" in trace_text
    assert "✅ `schedule_tool` 返回" in trace_text
    assert "开会" in trace_text

    assert runner.outcome.response == "明天没有安排"
    assert runner.outcome.tool_calls == [
        {"name": "schedule_tool", "args": {"action": "list"}}
    ]
    # 中间推理 + 工具调用/结果都进入思考过程
    assert "我先查一下日程" in runner.outcome.reasoning
    assert "schedule_tool" in runner.outcome.reasoning
    # messages 中包含两轮 AI 消息和工具消息
    assert [type(m).__name__ for m in runner.outcome.messages] == [
        "AIMessage", "ToolMessage", "AIMessage",
    ]
    assert runner.outcome.reasoning_ms is not None


@pytest.mark.asyncio
async def test_runner_keeps_model_reasoning_content():
    events = [
        ("messages", (_chunk(
            "",
            message_id="call-1",
            additional_kwargs={"reasoning_content": "先想一想"},
        ), {"langgraph_node": "agent"})),
        ("messages", (_chunk("最终答案", message_id="call-1"), {"langgraph_node": "agent"})),
        ("updates", {"agent": {"messages": [AIMessage(content="最终答案")]}}),
    ]
    runner = AgentStreamRunner(FakeStreamingGraph(events), {"messages": []})
    emitted = await _collect(runner)

    think = "".join(e["text"] for e in emitted if e["type"] == "trace")
    assert think == "先想一想"
    assert runner.outcome.response == "最终答案"


@pytest.mark.asyncio
async def test_runner_handles_non_streaming_final_message():
    """模型没有 token 增量时，用 updates 里的完整回复补齐答案"""
    events = [
        ("updates", {"agent": {"messages": [AIMessage(content="直接回答")]}}),
    ]
    runner = AgentStreamRunner(FakeStreamingGraph(events), {"messages": []})
    emitted = await _collect(runner)

    assert {"type": "delta", "text": "直接回答"} in emitted
    assert runner.outcome.response == "直接回答"


@pytest.mark.asyncio
async def test_chat_stream_endpoint_error_rolls_back_history(
    client: AsyncClient,
    db_session,
    auth_headers: dict,
    monkeypatch,
):
    """Agent 抛错时发送 error 事件，并撤回刚加入的用户消息"""
    from backend.app.routers import chat as chat_router

    class RaisingGraph:
        async def astream(self, graph_input, stream_mode=None):
            yield ("messages", (_chunk("半截", message_id="call-1"), {"langgraph_node": "agent"}))
            raise RuntimeError("boom")

    monkeypatch.setattr(chat_router, "get_agent_graph", lambda: RaisingGraph())

    class TestSessionContext:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc_info):
            return False

    monkeypatch.setattr(
        chat_router, "async_session_factory", lambda: TestSessionContext()
    )

    response = await client.post(
        "/api/chat/stream",
        json={"message": "你好", "session_id": "stream-error-session"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert "event: error" in response.text
    assert "开小差" in response.text
    history = await chat_router.sessions.get(1, "stream-error-session")
    assert not history  # 用户消息已回滚，没有留下半轮对话
    await chat_router.sessions.delete(1, "stream-error-session")


@pytest.mark.asyncio
async def test_with_heartbeats_passes_events():
    async def source():
        yield {"type": "trace", "text": "a"}
        yield {"type": "delta", "text": "b"}

    received = [event async for event in with_heartbeats(source(), interval=10)]
    assert received == [
        {"type": "trace", "text": "a"},
        {"type": "delta", "text": "b"},
    ]


def test_sse_event_encoding():
    frame = sse_event({"type": "trace", "text": "思考中"})
    assert frame.startswith("event: trace\ndata: ")
    assert frame.endswith("\n\n")
    payload = json.loads(frame.split("data: ", 1)[1].strip())
    assert payload == {"type": "trace", "text": "思考中"}


def test_tool_call_formatting():
    block = format_tool_call("schedule_tool", {"action": "create", "title": "开会"})
    assert "schedule_tool" in block
    assert "开会" in block


@pytest.mark.asyncio
async def test_chat_stream_endpoint(
    client: AsyncClient,
    db_session,
    auth_headers: dict,
    monkeypatch,
):
    """端到端 SSE：meta → delta → done，并把推理过程写入数据库"""
    from backend.app.routers import chat as chat_router

    graph = FakeStreamingGraph([
        ("messages", (_chunk(
            "",
            message_id="call-1",
            additional_kwargs={"reasoning_content": "先想一下"},
        ), {"langgraph_node": "agent"})),
        ("messages", (_chunk("你好呀", message_id="call-1"), {"langgraph_node": "agent"})),
        ("updates", {"agent": {"messages": [AIMessage(content="你好呀")]}}),
    ])
    monkeypatch.setattr(chat_router, "get_agent_graph", lambda: graph)

    # 让路由持久化会话时使用测试数据库，而不是生产 SQLite 文件
    class TestSessionContext:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc_info):
            return False

    monkeypatch.setattr(
        chat_router, "async_session_factory", lambda: TestSessionContext()
    )

    response = await client.post(
        "/api/chat/stream",
        json={"message": "打个招呼", "session_id": "stream-test-session"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    body = response.text
    assert "event: meta" in body
    assert "event: delta" in body
    assert "event: done" in body
    done_payload = None
    for frame in body.split("\n\n"):
        for line in frame.splitlines():
            if line.startswith("data: "):
                payload = json.loads(line[6:])
                if payload.get("type") == "done":
                    done_payload = payload
    assert done_payload is not None
    assert done_payload["response"] == "你好呀"
    assert done_payload["session_id"] == "stream-test-session"
    assert done_payload["reasoning"] == "先想一下"
    assert isinstance(done_payload["reasoning_ms"], int)

    # 历史接口也要返回推理过程，重开会话仍可展开查看
    conv_response = await client.get(
        "/api/chat/conversations/stream-test-session", headers=auth_headers
    )
    assert conv_response.status_code == 200
    rows = conv_response.json()["messages"]
    assert rows[-1]["reasoning"] == "先想一下"
    assert rows[-1]["reasoning_ms"] == done_payload["reasoning_ms"]

    history = await chat_router.sessions.get(1, "stream-test-session")
    assert history is not None
    assert history[-1].content == "你好呀"
    await chat_router.sessions.delete(1, "stream-test-session")
