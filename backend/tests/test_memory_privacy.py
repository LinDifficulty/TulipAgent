"""长期记忆隐私测试 — 所有记忆仅本人可见，不允许共享"""
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.agent.context import (
    current_account_id,
    current_group_id,
    current_is_admin,
)
from backend.app.models.account import Account
from backend.app.models.group import UserGroup
from backend.app.models.memory import Memory

# 与 conftest 相同的测试数据库文件（表结构由 conftest 的 autouse fixture 管理）
TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def privacy_accounts(db_session: AsyncSession):
    db_session.add_all(
        [
            UserGroup(id=1, name="记忆隐私测试组"),
            Account(id=1, token="mem_admin", nickname="管理员", role="admin", group_id=1),
            Account(id=2, token="mem_member", nickname="同组成员", role="user", group_id=1),
            Account(id=3, token="mem_outsider", nickname="无组成员", role="user", group_id=None),
        ]
    )
    await db_session.commit()
    return {"group_id": 1}


@pytest.fixture
def agent_ctx(monkeypatch):
    """把 Agent 工具 / 图的数据库会话切到测试库，并提供账户上下文切换"""
    import backend.app.agent.tools as agent_tools
    from backend.app.agent import graph as graph_module

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    monkeypatch.setattr(graph_module, "async_session_factory", test_session_factory)

    class Switcher:
        def set(self, account_id: str, group_id, is_admin: bool = False):
            current_account_id.set(account_id)
            current_group_id.set(group_id)
            current_is_admin.set(is_admin)

        def reset(self):
            current_account_id.set(None)
            current_group_id.set(None)
            current_is_admin.set(False)

    switcher = Switcher()
    yield switcher
    switcher.reset()


@pytest.mark.asyncio
async def test_rest_memories_are_private_to_owner(
    client: AsyncClient, db_session: AsyncSession, privacy_accounts
):
    """创建记忆不写组归属；即使请求带共享字段也不会共享给别人"""
    resp = await client.post(
        "/api/memories/",
        headers=auth("mem_admin"),
        json={
            "content": "管理员喜欢喝美式咖啡",
            "category": "habit",
            "scope": "shared",
            "shared_with": ["2"],
        },
    )
    assert resp.status_code == 200, resp.text
    created = resp.json()
    assert created["account_id"] == 1

    async with AsyncSession(test_engine, expire_on_commit=False) as session:
        memory = await session.get(Memory, created["id"])
        assert memory is not None
        assert memory.group_id is None

    # 本人能看到
    resp = await client.get("/api/memories/", headers=auth("mem_admin"))
    assert resp.status_code == 200
    assert [item["id"] for item in resp.json()] == [created["id"]]

    # 同组成员与无组成员都看不到
    for token in ("mem_member", "mem_outsider"):
        resp = await client.get("/api/memories/", headers=auth(token))
        assert resp.status_code == 200
        assert resp.json() == []


@pytest.mark.asyncio
async def test_rest_memory_update_delete_owner_only(
    client: AsyncClient, db_session: AsyncSession, privacy_accounts
):
    """只有创建者本人可以修改或删除记忆（管理员也不行）"""
    db_session.add_all(
        [
            Memory(content="管理员的秘密", category="user_fact", account_id=1, group_id=1),
            Memory(content="成员自己的记忆", category="habit", account_id=2),
        ]
    )
    await db_session.commit()
    admin_memory = await db_session.scalar(
        select(Memory).where(Memory.account_id == 1)
    )
    member_memory = await db_session.scalar(
        select(Memory).where(Memory.account_id == 2)
    )

    # 同组成员（普通用户）不能改 / 删管理员的记忆
    resp = await client.put(
        f"/api/memories/{admin_memory.id}",
        headers=auth("mem_member"),
        json={"content": "篡改"},
    )
    assert resp.status_code == 403
    resp = await client.delete(
        f"/api/memories/{admin_memory.id}", headers=auth("mem_member")
    )
    assert resp.status_code == 403

    # 管理员也不能改 / 删他人的私人记忆
    resp = await client.put(
        f"/api/memories/{member_memory.id}",
        headers=auth("mem_admin"),
        json={"content": "篡改"},
    )
    assert resp.status_code == 403
    resp = await client.delete(
        f"/api/memories/{member_memory.id}", headers=auth("mem_admin")
    )
    assert resp.status_code == 403

    # 本人可以修改和删除
    resp = await client.put(
        f"/api/memories/{member_memory.id}",
        headers=auth("mem_member"),
        json={"content": "成员更新后的记忆"},
    )
    assert resp.status_code == 200
    assert resp.json()["content"] == "成员更新后的记忆"
    resp = await client.delete(
        f"/api/memories/{member_memory.id}", headers=auth("mem_member")
    )
    assert resp.status_code == 200

    # 管理员自己的记忆仍可正常修改
    resp = await client.put(
        f"/api/memories/{admin_memory.id}",
        headers=auth("mem_admin"),
        json={"content": "管理员更新后的记忆"},
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_agent_memory_tool_is_private(privacy_accounts, db_session, agent_ctx):
    """memory_tool 不暴露共享参数，保存不写组归属，只能检索 / 修改自己的记忆"""
    from backend.app.agent.tools import MemoryToolInput, memory_tool

    assert "scope" not in MemoryToolInput.model_fields

    agent_ctx.set("1", 1)
    result = await memory_tool.ainvoke(
        {"action": "save", "content": "管理员喜欢美式咖啡", "category": "habit"}
    )
    assert "已记住" in result

    async with AsyncSession(test_engine, expire_on_commit=False) as session:
        memory = await session.scalar(
            select(Memory).where(Memory.content == "管理员喜欢美式咖啡")
        )
        assert memory is not None
        assert memory.account_id == 1
        assert memory.group_id is None
        memory_id = memory.id

    # 同组成员 recall 看不到
    agent_ctx.set("2", 1)
    result = await memory_tool.ainvoke({"action": "recall", "query": "咖啡"})
    assert "还没有保存过记忆" in result

    # 本人 recall 能看到
    agent_ctx.set("1", 1)
    result = await memory_tool.ainvoke({"action": "recall", "query": "咖啡"})
    assert f"[{memory_id}]" in result

    # 同组成员不能修改 / 删除别人的记忆
    agent_ctx.set("2", 1)
    assert "无权" in await memory_tool.ainvoke(
        {"action": "update", "memory_id": memory_id, "content": "篡改"}
    )
    assert "无权" in await memory_tool.ainvoke(
        {"action": "delete", "memory_id": memory_id}
    )

    # 管理员身份也不能操作他人的记忆
    await memory_tool.ainvoke(
        {"action": "save", "content": "成员的习惯", "category": "habit"}
    )
    async with AsyncSession(test_engine, expire_on_commit=False) as session:
        member_memory = await session.scalar(
            select(Memory).where(Memory.content == "成员的习惯")
        )
        assert member_memory is not None
        member_memory_id = member_memory.id

    agent_ctx.set("1", 1, is_admin=True)
    assert "无权" in await memory_tool.ainvoke(
        {"action": "update", "memory_id": member_memory_id, "content": "管理员篡改"}
    )
    assert "无权" in await memory_tool.ainvoke(
        {"action": "delete", "memory_id": member_memory_id}
    )

    # 本人修改自己的记忆仍正常
    agent_ctx.set("1", 1)
    assert "已更新记忆" in await memory_tool.ainvoke(
        {"action": "update", "memory_id": memory_id, "content": "管理员喜欢拿铁"}
    )


@pytest.mark.asyncio
async def test_graph_memory_context_only_reads_own_memories(
    privacy_accounts, db_session, agent_ctx
):
    """注入系统提示的长期记忆只包含当前账号自己的记忆"""
    from backend.app.agent.graph import _get_memory_context

    db_session.add_all(
        [
            Memory(
                content="管理员的咖啡偏好",
                category="habit",
                keywords="咖啡",
                account_id=1,
                group_id=1,
            ),
            Memory(
                content="同组成员的咖啡偏好",
                category="habit",
                keywords="咖啡",
                account_id=2,
                group_id=1,
            ),
        ]
    )
    await db_session.commit()

    context = await _get_memory_context("1", "咖啡")
    assert "管理员的咖啡偏好" in context
    assert "同组成员的咖啡偏好" not in context

    # 无效账号不会退化成读取全部记忆
    assert await _get_memory_context("", "咖啡") == ""


@pytest.mark.asyncio
async def test_offline_snapshot_includes_only_own_memories(
    client: AsyncClient, db_session: AsyncSession, privacy_accounts
):
    """离线快照只缓存当前账号自己的记忆"""
    db_session.add_all(
        [
            Memory(content="管理员离线记忆", category="habit", account_id=1, group_id=1),
            Memory(content="同组成员离线记忆", category="habit", account_id=2, group_id=1),
        ]
    )
    await db_session.commit()

    resp = await client.get("/api/offline/snapshot", headers=auth("mem_admin"))
    assert resp.status_code == 200, resp.text
    contents = [item["content"] for item in resp.json()["memories"]]
    assert "管理员离线记忆" in contents
    assert "同组成员离线记忆" not in contents
