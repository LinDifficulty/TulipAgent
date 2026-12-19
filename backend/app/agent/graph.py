"""LangGraph Agent 工作流"""
import logging
from datetime import datetime, timezone
from typing import Annotated, Sequence, TypedDict
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from sqlalchemy import select, or_

from ..database import async_session_factory
from ..models.account import Account
from ..models.memory import Memory
from .tools import get_all_tools
from .prompts import get_system_prompt
from .context import current_call_scenario
from .llm_factory import get_llm, get_call_llm
from .memory_utils import (
    FALLBACK_MEMORY_COUNT,
    MAX_MEMORY_CONTEXT,
    MIN_RELEVANCE_SCORE,
    score_memory_relevance,
)
from .message_utils import content_to_text

logger = logging.getLogger(__name__)


# Agent 状态
class AgentState(TypedDict):
    """Agent 状态定义"""
    messages: Annotated[Sequence[BaseMessage], lambda x, y: x + y]
    user_id: str
    account_id: str
    group_id: int | None


async def _get_user_nickname(account_id: str) -> str:
    """从数据库获取账户昵称。

    修复：原实现用 settings.USERS.get(account_id) 查静态配置，
    而 USERS 的键与 account_id 不一致，昵称从未生效。
    """
    try:
        async with async_session_factory() as session:
            account = await session.get(Account, int(account_id))
            if account and account.nickname:
                return account.nickname
    except Exception:
        logger.warning("Failed to load account nickname, using default", exc_info=True)
    return "用户"


def _last_user_message(messages: Sequence[BaseMessage]) -> str:
    """取最近一条用户消息中「用户实际输入的文字」，用于记忆相关性评分。

    多模态消息的 content 里可能混有图片 base64 和整份附件正文，
    直接参与 n-gram 评分会稀释用户问题、导致相关记忆被过滤。
    发送时把用户原文写入 additional_kwargs["user_text"]，这里优先使用它。
    """
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage) and not getattr(msg, "tool_calls", None):
            user_text = (getattr(msg, "additional_kwargs", None) or {}).get("user_text")
            if isinstance(user_text, str) and user_text.strip():
                return user_text
            return content_to_text(msg.content)
    return ""


async def _get_memory_context(account_id: str, group_id: int | None, user_message: str) -> str:
    """按相关性加载长期记忆，注入系统提示。

    修复：原实现始终取最新 20 条注入，无关记忆浪费 token 且可能误导回答。
    现在用字符 n-gram 重叠度对最新 200 条评分，取 top 相关记忆；
    无命中时退回最近几条，保证长期记忆仍可用。
    """
    try:
        account_id_int = int(account_id) if account_id and account_id.isdigit() else None
        stmt = select(Memory)
        if group_id is not None:
            stmt = stmt.where(or_(
                Memory.group_id == group_id,
                Memory.account_id == account_id_int,
            ))
        elif account_id_int is not None:
            stmt = stmt.where(Memory.account_id == account_id_int)
        stmt = stmt.order_by(Memory.created_at.desc()).limit(200)

        async with async_session_factory() as session:
            result = await session.execute(stmt)
            memories = result.scalars().all()

        if not memories:
            return ""

        scored = [
            (score_memory_relevance(user_message, m.content or "", m.keywords), m)
            for m in memories
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        top_memories = [m for s, m in scored[:MAX_MEMORY_CONTEXT] if s >= MIN_RELEVANCE_SCORE]

        if not top_memories:
            # 稳定排序下同分保持时间新→旧，取最近几条即可
            top_memories = memories[:FALLBACK_MEMORY_COUNT]

        # 自动注入的记忆也记录使用时间，与 memory_tool(recall) 行为一致
        if top_memories:
            now = datetime.now(timezone.utc)
            for memory in top_memories:
                memory.last_used_at = now
            await session.commit()

        category_labels = {
            "user_fact": "用户偏好/事实",
            "important_date": "重要日期",
            "decision": "决定",
            "habit": "习惯",
        }
        lines = ["## 你记住的重要信息"]
        for m in top_memories:
            label = category_labels.get(m.category, "其他")
            lines.append(f"- [{label}] {m.content}")
        return "\n".join(lines)
    except Exception:
        logger.warning("Failed to load memories for context, continuing without them", exc_info=True)
        return ""


def create_agent_graph():
    """创建 Agent 图"""
    # 获取工具
    tools = get_all_tools()

    # 使用工厂创建 LLM 并绑定工具
    llm = get_llm()
    llm_with_tools = llm.bind_tools(tools)

    # 电话模式专用 LLM：强制关闭深度思考并使用最快模型（低延迟优先）
    try:
        call_llm_with_tools = get_call_llm().bind_tools(tools)
    except Exception:
        logger.warning("Failed to create call-mode LLM, falling back to main model", exc_info=True)
        call_llm_with_tools = llm_with_tools

    # 工具节点：工具异常转为错误消息反馈给 LLM，避免单次工具失败中断整轮对话
    tool_node = ToolNode(tools, handle_tool_errors=True)

    # 定义节点函数
    async def agent_node(state: AgentState):
        """Agent 节点 - 调用 LLM"""
        messages = state["messages"]
        account_id = state.get("account_id", state.get("user_id", ""))
        group_id = state.get("group_id")

        # 用户昵称（来自数据库 Account.nickname）
        user_name = await _get_user_nickname(account_id)

        # 长期记忆（按与最近一条用户消息的相关性筛选）
        user_message = _last_user_message(messages)
        memory_context = await _get_memory_context(account_id, group_id, user_message)

        # 构建系统提示（电话模式下附加口语化/简短播报要求）
        call_scenario = current_call_scenario.get()
        system_prompt = get_system_prompt(
            user_info=f"当前用户：{user_name}",
            memory_context=memory_context,
            call_scenario=call_scenario,
        )

        # 添加系统消息
        if not messages or not isinstance(messages[0], SystemMessage):
            messages = [SystemMessage(content=system_prompt)] + list(messages)

        # 调用 LLM（电话模式使用关闭深度思考的快速模型）
        active_llm = call_llm_with_tools if call_scenario else llm_with_tools
        response = await active_llm.ainvoke(messages)
        # 诊断日志：记录 LLM 是否返回了工具调用
        has_tool_calls = bool(getattr(response, "tool_calls", None))
        if has_tool_calls:
            tool_names = [tc["name"] for tc in response.tool_calls]
            logger.info(f"[Agent] LLM 请求调用工具: {tool_names}, args: {[tc.get('args', {}) for tc in response.tool_calls]}")
        else:
            logger.info(f"[Agent] LLM 直接回复（未调用任何工具），回复前50字: {str(response.content)[:50]}")
        return {"messages": [response]}

    def should_continue(state: AgentState) -> str:
        """判断是否需要继续调用工具"""
        messages = state["messages"]
        last_message = messages[-1]

        # 如果有工具调用，继续
        has_tool_calls = bool(getattr(last_message, "tool_calls", None))
        if has_tool_calls:
            logger.info(f"[Graph] should_continue → tools (调用 {[tc['name'] for tc in last_message.tool_calls]})")
            return "tools"
        # 否则结束
        logger.info(f"[Graph] should_continue → END（无工具调用，对话结束）")
        return END

    # 构建图
    workflow = StateGraph(AgentState)

    # 添加节点
    workflow.add_node("agent", agent_node)
    workflow.add_node("tools", tool_node)

    # 设置入口
    workflow.set_entry_point("agent")

    # 添加边
    workflow.add_conditional_edges(
        "agent",
        should_continue,
        {
            "tools": "tools",
            END: END,
        }
    )
    workflow.add_edge("tools", "agent")

    # 编译图
    graph = workflow.compile()
    return graph


# 全局 Agent 实例
_agent_graph = None


def get_agent_graph():
    """获取 Agent 图单例"""
    global _agent_graph
    if _agent_graph is None:
        _agent_graph = create_agent_graph()
    return _agent_graph


def reset_agent_graph():
    """重置 Agent 图（用于重新加载配置）"""
    global _agent_graph
    _agent_graph = None
