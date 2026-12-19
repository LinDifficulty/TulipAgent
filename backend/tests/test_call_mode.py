"""电话模式测试：系统提示口吻要求、请求参数解析与快速非思考模型"""
import json

import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage, HumanMessage

from backend.app.agent.context import current_call_scenario
from backend.app.agent.prompts import (
    CALL_SCENARIOS,
    get_system_prompt,
    resolve_call_scenario,
)


def test_system_prompt_without_call_mode():
    prompt = get_system_prompt()
    assert "电话模式" not in prompt


def test_system_prompt_with_call_scenario():
    prompt = get_system_prompt(call_scenario="sleep")
    assert "电话模式" in prompt
    assert "睡前闲聊" in prompt
    assert CALL_SCENARIOS["sleep"]["hint"] in prompt
    assert "不要使用任何 Markdown 标记" in prompt
    assert "逐句合成语音" in prompt


def test_resolve_call_scenario():
    assert resolve_call_scenario(False, "daily") is None
    assert resolve_call_scenario(False, None) is None
    assert resolve_call_scenario(True, None) == "daily"
    assert resolve_call_scenario(True, "  SLEEP ") == "sleep"
    assert resolve_call_scenario(True, "unknown-scene") == "daily"


class _CapturingStreamGraph:
    """在 astream 内部读取 contextvar，模拟真实 graph 节点读取情景"""

    def __init__(self):
        self.scenarios: list[str | None] = []
        self.replies: list[str] = []

    async def astream(self, graph_input, stream_mode=None):
        self.scenarios.append(current_call_scenario.get())
        self.replies.append(graph_input["messages"][-1].content)
        yield (
            "updates",
            {"agent": {"messages": [AIMessage(content="好的，马上办")]}},
        )


class _CapturingInvokeGraph:
    def __init__(self):
        self.scenarios: list[str | None] = []

    async def ainvoke(self, graph_input):
        self.scenarios.append(current_call_scenario.get())
        return {"messages": [AIMessage(content="收到")]}


def _make_session_factory(db_session):
    class TestSessionContext:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc_info):
            return False

    return lambda: TestSessionContext()


@pytest.mark.asyncio
async def test_stream_sets_call_scenario_context(
    client: AsyncClient,
    db_session,
    auth_headers: dict,
    monkeypatch,
):
    from backend.app.routers import chat as chat_router

    graph = _CapturingStreamGraph()
    monkeypatch.setattr(chat_router, "get_agent_graph", lambda: graph)
    monkeypatch.setattr(
        chat_router, "async_session_factory", _make_session_factory(db_session)
    )

    response = await client.post(
        "/api/chat/stream",
        json={
            "message": "晚安",
            "session_id": "call-mode-stream",
            "call_mode": True,
            "call_scenario": "sleep",
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert "event: done" in response.text
    assert graph.scenarios == ["sleep"]
    await chat_router.sessions.delete(1, "call-mode-stream")

    # 普通聊天不附加电话模式提示
    response = await client.post(
        "/api/chat/stream",
        json={"message": "你好", "session_id": "call-mode-stream"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert graph.scenarios == ["sleep", None]
    await chat_router.sessions.delete(1, "call-mode-stream")


@pytest.mark.asyncio
async def test_send_defaults_to_daily_call_scenario(
    client: AsyncClient,
    db_session,
    auth_headers: dict,
    monkeypatch,
):
    from backend.app.routers import chat as chat_router

    graph = _CapturingInvokeGraph()
    monkeypatch.setattr(chat_router, "get_agent_graph", lambda: graph)

    response = await client.post(
        "/api/chat/send",
        json={"message": "今天天气怎么样", "call_mode": True},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["response"] == "收到"
    assert graph.scenarios == ["daily"]
    await chat_router.sessions.delete(
        1, response.json()["session_id"]
    )


def test_get_call_llm_disables_thinking_and_uses_fast_model(monkeypatch):
    """电话模式：强制关闭 DeepSeek 深度思考，并优先使用最快的配置模型"""
    from backend.app.agent import llm_factory
    from backend.app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "LLM_PROVIDER", "deepseek")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(settings, "DEEPSEEK_MODEL", "deepseek-v4-pro")
    monkeypatch.setattr(settings, "DEEPSEEK_CALL_MODEL", "deepseek-flash")

    call_llm = llm_factory.get_call_llm()
    assert call_llm.model_name == "deepseek-flash"
    assert call_llm.extra_body == {"thinking": {"type": "disabled"}}

    # 默认主模型配置不受影响（不会意外关闭思考）
    main_llm = llm_factory.get_llm()
    assert main_llm.model_name == "deepseek-v4-pro"
    assert getattr(main_llm, "extra_body", None) in (None, {})


class _FakeBoundLLM:
    def __init__(self, label: str, recorder: list):
        self.label = label
        self.recorder = recorder

    async def ainvoke(self, messages):
        self.recorder.append((self.label, list(messages)))
        return AIMessage(content=f"{self.label} reply")


class _FakeLLM:
    def __init__(self, label: str, recorder: list):
        self.label = label
        self.recorder = recorder

    def bind_tools(self, tools):
        return _FakeBoundLLM(self.label, self.recorder)


@pytest.mark.asyncio
async def test_graph_agent_node_uses_call_llm_in_call_mode(monkeypatch):
    """graph 在电话模式上下文下切换到关闭思考的专用 LLM，普通聊天仍用主模型"""
    from backend.app.agent import graph as graph_module

    recorder: list = []
    monkeypatch.setattr(graph_module, "get_all_tools", lambda: [])
    monkeypatch.setattr(graph_module, "get_llm", lambda: _FakeLLM("main", recorder))
    monkeypatch.setattr(graph_module, "get_call_llm", lambda: _FakeLLM("call", recorder))

    async def fake_nickname(account_id):
        return "测试用户"

    async def fake_memory(account_id, group_id, user_message):
        return ""

    monkeypatch.setattr(graph_module, "_get_user_nickname", fake_nickname)
    monkeypatch.setattr(graph_module, "_get_memory_context", fake_memory)

    graph = graph_module.create_agent_graph()
    state = {
        "messages": [HumanMessage(content="你好")],
        "user_id": "1",
        "account_id": "1",
        "group_id": None,
    }

    # 普通聊天 → 主模型
    await graph.ainvoke(state)
    assert [label for label, _ in recorder] == ["main"]
    assert "电话模式" not in recorder[-1][1][0].content

    # 电话模式 → 专用快速模型，并附带电话模式系统提示
    token = current_call_scenario.set("daily")
    try:
        await graph.ainvoke(state)
    finally:
        current_call_scenario.reset(token)
    assert [label for label, _ in recorder] == ["main", "call"]
    assert "电话模式" in recorder[-1][1][0].content
