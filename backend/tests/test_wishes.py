"""愿望 / 礼物清单测试 — 默认不共享、可选指定共享、权限与 Agent 工具"""
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.models.account import Account
from backend.app.models.group import UserGroup
from backend.app.models.wish import WishItem

TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def wish_accounts(db_session: AsyncSession):
    """同组三个成员（1=小塔、2=小郁、5=小梅）、另一个家庭、无组用户"""
    db_session.add_all(
        [
            UserGroup(id=1, name="愿望测试组"),
            UserGroup(id=2, name="另一个家庭"),
            Account(id=1, token="wish_user1", nickname="小塔", role="user", group_id=1),
            Account(id=2, token="wish_user2", nickname="小郁", role="user", group_id=1),
            Account(id=3, token="wish_outsider", nickname="路人", role="user", group_id=None),
            Account(id=4, token="wish_other", nickname="别家人", role="user", group_id=2),
            Account(id=5, token="wish_user5", nickname="小梅", role="user", group_id=1),
            Account(id=6, token="wish_admin", nickname="管理员", role="admin", group_id=2),
        ]
    )
    await db_session.commit()
    return {"group_id": 1}


async def create_wish(client: AsyncClient, token: str, **overrides):
    payload = {
        "title": "机械键盘",
        "description": "想要一把静音红轴的",
        "url": "https://example.com/keyboard",
        "price": 399.5,
        "category": "wish",
    }
    payload.update(overrides)
    return await client.post("/api/wishes/", json=payload, headers=auth(token))


@pytest.mark.asyncio
async def test_create_wish_defaults_to_personal(client: AsyncClient, wish_accounts):
    """默认不共享：不传 scope / shared_with 时创建为个人愿望"""
    resp = await create_wish(client, "wish_user1")
    assert resp.status_code == 200, resp.text
    wish = resp.json()
    assert wish["scope"] == "personal"
    assert wish["shared_with"] == []
    assert wish["category"] == "wish"
    assert wish["status"] == "wanted"
    assert wish["price"] == 399.5
    assert wish["created_by"] == "1"
    assert "group_id" not in wish

    # 显式 personal 同样不共享
    resp = await create_wish(
        client, "wish_user1", title="一起看一次海", category="gift", scope="personal"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["scope"] == "personal"
    assert resp.json()["shared_with"] == []

    # scope=personal 优先于 shared_with，共享成员被清空
    resp = await create_wish(
        client, "wish_user1", title="私密愿望", scope="personal", shared_with=["2"]
    )
    assert resp.status_code == 200, resp.text
    personal = resp.json()
    assert personal["scope"] == "personal"
    assert personal["shared_with"] == []


@pytest.mark.asyncio
async def test_create_wish_targeted_sharing_validation(
    client: AsyncClient, wish_accounts
):
    """指定共享仍可用，并校验共享成员"""
    # 非法可见范围
    resp = await create_wish(client, "wish_user1", scope="group")
    assert resp.status_code == 400
    assert "可见范围" in resp.json()["detail"]

    # 声明 shared 但未指定共享成员
    resp = await create_wish(client, "wish_user1", scope="shared", shared_with=[])
    assert resp.status_code == 400
    assert "至少" in resp.json()["detail"]

    # 只能共享给自己
    resp = await create_wish(client, "wish_user1", scope="shared", shared_with=["1"])
    assert resp.status_code == 400
    assert "其他成员" in resp.json()["detail"]

    # 不能共享给非同组成员
    resp = await create_wish(client, "wish_user1", scope="shared", shared_with=["4"])
    assert resp.status_code == 400
    assert "同组成员" in resp.json()["detail"]

    # 不存在的成员
    resp = await create_wish(client, "wish_user1", scope="shared", shared_with=["99"])
    assert resp.status_code == 400
    assert "未找到共享成员" in resp.json()["detail"]

    # 传了 shared_with 但没传 scope：视为指定共享并自动去重
    resp = await create_wish(client, "wish_user1", shared_with=["2", "2"])
    assert resp.status_code == 200, resp.text
    wish = resp.json()
    assert wish["scope"] == "shared"
    assert wish["shared_with"] == ["2"]
    assert "group_id" not in wish


@pytest.mark.asyncio
async def test_wish_visibility_personal_and_targeted(
    client: AsyncClient, wish_accounts
):
    """个人愿望仅自己可见；指定共享仅创建者和被指定成员可见（不支持组内共享）"""
    personal = (await create_wish(client, "wish_user1", title="只给自己看的愿望")).json()
    shared = (
        await create_wish(client, "wish_user1", title="共享给伴侣的愿望", shared_with=["2"])
    ).json()

    # 创建者能看到两条
    resp = await client.get("/api/wishes/", headers=auth("wish_user1"))
    assert {item["id"] for item in resp.json()} == {personal["id"], shared["id"]}

    # 被共享的伴侣只能看到共享的那条
    resp = await client.get("/api/wishes/", headers=auth("wish_user2"))
    assert [item["id"] for item in resp.json()] == [shared["id"]]
    assert (await client.get(f"/api/wishes/{shared['id']}", headers=auth("wish_user2"))).status_code == 200
    assert (await client.get(f"/api/wishes/{personal['id']}", headers=auth("wish_user2"))).status_code == 403

    # 同组未被指定的成员看不到任何一条（不支持组内共享）
    for token in ("wish_user5", "wish_outsider", "wish_other"):
        resp = await client.get("/api/wishes/", headers=auth(token))
        assert resp.json() == []
        assert (await client.get(f"/api/wishes/{shared['id']}", headers=auth(token))).status_code == 403


@pytest.mark.asyncio
async def test_wish_update_status_and_delete_permissions(
    client: AsyncClient, wish_accounts
):
    """共享成员可以更新状态；编辑 / 删除仅创建者（或管理员）"""
    wish = (await create_wish(client, "wish_user1", shared_with=["2"])).json()
    wish_id = wish["id"]

    # 共享成员标记为已准备
    resp = await client.post(
        f"/api/wishes/{wish_id}/status",
        json={"status": "planned"},
        headers=auth("wish_user2"),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "planned"

    # 非法状态
    resp = await client.post(
        f"/api/wishes/{wish_id}/status",
        json={"status": "unknown"},
        headers=auth("wish_user2"),
    )
    assert resp.status_code == 400

    # 共享成员不能编辑标题 / 删除
    resp = await client.put(
        f"/api/wishes/{wish_id}", json={"title": "改个名"}, headers=auth("wish_user2")
    )
    assert resp.status_code == 403
    resp = await client.delete(
        f"/api/wishes/{wish_id}", headers=auth("wish_user2")
    )
    assert resp.status_code == 403

    # 非法可见范围
    resp = await client.put(
        f"/api/wishes/{wish_id}", json={"scope": "group"}, headers=auth("wish_user1")
    )
    assert resp.status_code == 400

    # 创建者修改内容，共享范围保持不变
    resp = await client.put(
        f"/api/wishes/{wish_id}",
        json={"title": "静音机械键盘", "status": "received"},
        headers=auth("wish_user1"),
    )
    assert resp.status_code == 200
    updated = resp.json()
    assert updated["title"] == "静音机械键盘"
    assert updated["status"] == "received"
    assert updated["scope"] == "shared"
    assert updated["shared_with"] == ["2"]

    # 取消共享（scope=personal）：共享成员不再可见，也不能再改状态
    resp = await client.put(
        f"/api/wishes/{wish_id}", json={"scope": "personal"}, headers=auth("wish_user1")
    )
    assert resp.status_code == 200
    unshared = resp.json()
    assert unshared["scope"] == "personal"
    assert unshared["shared_with"] == []
    assert (await client.get("/api/wishes/", headers=auth("wish_user2"))).json() == []
    resp = await client.post(
        f"/api/wishes/{wish_id}/status",
        json={"status": "wanted"},
        headers=auth("wish_user2"),
    )
    assert resp.status_code == 403

    # 个人愿望改为共享时必须提供共享成员
    resp = await client.put(
        f"/api/wishes/{wish_id}", json={"scope": "shared"}, headers=auth("wish_user1")
    )
    assert resp.status_code == 400

    # 指定共享给伴侣后，伴侣重新可见
    resp = await client.put(
        f"/api/wishes/{wish_id}",
        json={"scope": "shared", "shared_with": ["2"]},
        headers=auth("wish_user1"),
    )
    assert resp.status_code == 200
    assert resp.json()["scope"] == "shared"
    assert resp.json()["shared_with"] == ["2"]
    assert [
        item["id"]
        for item in (await client.get("/api/wishes/", headers=auth("wish_user2"))).json()
    ] == [wish_id]

    # 已共享时只传 scope=shared 会保留原共享成员
    resp = await client.put(
        f"/api/wishes/{wish_id}", json={"scope": "shared"}, headers=auth("wish_user1")
    )
    assert resp.status_code == 200
    assert resp.json()["shared_with"] == ["2"]

    # 清空 shared_with（不传 scope）同样视为取消共享
    resp = await client.put(
        f"/api/wishes/{wish_id}", json={"shared_with": []}, headers=auth("wish_user1")
    )
    assert resp.status_code == 200
    assert resp.json()["scope"] == "personal"
    assert resp.json()["shared_with"] == []
    assert (await client.get("/api/wishes/", headers=auth("wish_user2"))).json() == []

    # 创建者删除
    resp = await client.delete(f"/api/wishes/{wish_id}", headers=auth("wish_user1"))
    assert resp.status_code == 200
    assert (await client.get("/api/wishes/", headers=auth("wish_user1"))).json() == []


@pytest.mark.asyncio
async def test_admin_wish_update_validates_against_creator_group(
    client: AsyncClient, wish_accounts
):
    """管理员代改他人愿望时，共享对象必须按创建者所在家庭组校验"""
    wish = (await create_wish(client, "wish_user1", title="小塔的愿望")).json()
    wish_id = wish["id"]

    # 管理员（组 2）可以共享给创建者（组 1）的同组成员，并保留原共享范围
    resp = await client.put(
        f"/api/wishes/{wish_id}",
        json={"shared_with": ["2"]},
        headers=auth("wish_admin"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["scope"] == "shared"
    assert resp.json()["shared_with"] == ["2"]
    assert [
        item["id"]
        for item in (await client.get("/api/wishes/", headers=auth("wish_user2"))).json()
    ] == [wish_id]

    # 不能共享给管理员自己家庭组的成员（与创建者不同组）
    for target in ("4", "6"):
        resp = await client.put(
            f"/api/wishes/{wish_id}",
            json={"shared_with": [target]},
            headers=auth("wish_admin"),
        )
        assert resp.status_code == 400
        assert "同组成员" in resp.json()["detail"]

    # 只改标题时不触碰共享范围
    resp = await client.put(
        f"/api/wishes/{wish_id}",
        json={"title": "管理员改过的标题"},
        headers=auth("wish_admin"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["title"] == "管理员改过的标题"
    assert resp.json()["scope"] == "shared"
    assert resp.json()["shared_with"] == ["2"]

    # 管理员也可以对个人愿望按创建者所在组指定共享
    personal = (
        await create_wish(client, "wish_user1", title="小塔的私密愿望")
    ).json()
    resp = await client.put(
        f"/api/wishes/{personal['id']}",
        json={"scope": "shared", "shared_with": ["2"]},
        headers=auth("wish_admin"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["scope"] == "shared"
    assert resp.json()["shared_with"] == ["2"]


@pytest.mark.asyncio
async def test_wish_unauthenticated(client: AsyncClient, wish_accounts):
    response = await client.get("/api/wishes/")
    assert response.status_code in (401, 403)


@pytest.fixture
def wish_tool_context(monkeypatch):
    """把 Agent 工具的数据库会话切到测试引擎，并设置当前账户上下文"""
    import backend.app.agent.tools as agent_tools
    from backend.app.agent.context import (
        current_account_id,
        current_group_id,
        current_is_admin,
    )

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    current_account_id.set("1")
    current_group_id.set(1)
    current_is_admin.set(False)
    yield
    current_account_id.set(None)
    current_group_id.set(None)
    current_is_admin.set(False)


@pytest.mark.asyncio
async def test_agent_wish_tool_default_personal(wish_accounts, wish_tool_context):
    """Agent：添加时不传 shared_with 默认不共享；非法参数给出中文提示"""
    from backend.app.agent.tools import wish_tool

    # 不传 shared_with / scope → 默认不共享
    result = await wish_tool.ainvoke({"action": "add", "title": "新手机"})
    assert "已添加愿望「新手机」" in result
    assert "不共享" in result

    # 显式 personal + 传了 shared_with → personal 优先，不共享
    result = await wish_tool.ainvoke(
        {"action": "add", "title": "私密心愿", "scope": "personal", "shared_with": "小郁"}
    )
    assert "已添加愿望「私密心愿」" in result
    assert "不共享" in result

    # 声明 shared 但没有共享成员
    result = await wish_tool.ainvoke(
        {"action": "add", "title": "无对象", "scope": "shared"}
    )
    assert "共享时" in result

    # 非法可见范围
    result = await wish_tool.ainvoke(
        {"action": "add", "title": "错范围", "scope": "group"}
    )
    assert "可见范围" in result

    async with AsyncSession(test_engine) as session:
        wishes = list(
            (
                await session.execute(
                    select(WishItem).where(WishItem.title.in_(["新手机", "私密心愿"]))
                )
            ).scalars().all()
        )
        assert {wish.title for wish in wishes} == {"新手机", "私密心愿"}
        for wish in wishes:
            assert wish.scope == "personal"
            assert wish.shared_with is None
            assert wish.group_id is None

    result = await wish_tool.ainvoke({"action": "list"})
    assert "新手机" in result
    assert "不共享" in result


@pytest.mark.asyncio
async def test_agent_wish_tool_shared_flow(wish_accounts, wish_tool_context):
    """Agent：指定共享 / 查看 / 标记状态 / 修改共享范围 / 删除"""
    from backend.app.agent.context import current_account_id
    from backend.app.agent.tools import wish_tool

    # 用昵称指定共享成员
    result = await wish_tool.ainvoke(
        {
            "action": "add",
            "title": "咖啡机",
            "price": 699,
            "category": "gift",
            "shared_with": "小郁",
            "url": "https://example.com/coffee",
        }
    )
    assert "已添加愿望「咖啡机」" in result
    assert "仅共享给 2" in result

    async with AsyncSession(test_engine) as session:
        wish = await session.scalar(select(WishItem).where(WishItem.title == "咖啡机"))
        assert wish is not None
        assert wish.scope == "shared"
        assert wish.shared_with == '["2"]'
        assert wish.group_id is None
        assert wish.status == "wanted"
        wish_id = wish.id

    # 再添加一条默认不共享的愿望
    result = await wish_tool.ainvoke({"action": "add", "title": "自己的小愿望"})
    assert "不共享" in result
    async with AsyncSession(test_engine) as session:
        personal = await session.scalar(
            select(WishItem).where(WishItem.title == "自己的小愿望")
        )
        personal_id = personal.id

    # 创建者 list 能看到两条，并区分共享范围
    result = await wish_tool.ainvoke({"action": "list"})
    assert f"[{wish_id}] 咖啡机" in result
    assert "¥699" in result
    assert "仅共享给 2" in result
    assert f"[{personal_id}] 自己的小愿望" in result
    assert "不共享" in result

    # 被共享的小郁：能看到共享的、看不到个人的；可以标记状态，但不能修改
    current_account_id.set("2")
    result = await wish_tool.ainvoke({"action": "list"})
    assert "咖啡机" in result
    assert "自己的小愿望" not in result
    result = await wish_tool.ainvoke(
        {"action": "set_status", "wish_id": wish_id, "status": "planned"}
    )
    assert "已准备" in result
    result = await wish_tool.ainvoke(
        {"action": "set_status", "wish_id": personal_id, "status": "received"}
    )
    assert "无权操作" in result
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "title": "偷偷改名"}
    )
    assert "无权修改" in result

    # 创建者修改内容（保持共享），再改为不共享
    current_account_id.set("1")
    result = await wish_tool.ainvoke(
        {
            "action": "update",
            "wish_id": wish_id,
            "title": "意式咖啡机",
            "status": "received",
        }
    )
    assert "已更新愿望「意式咖啡机」" in result
    assert "仅共享给 2" in result

    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "scope": "personal"}
    )
    assert "已更新愿望「意式咖啡机」" in result
    assert "不共享" in result
    async with AsyncSession(test_engine) as session:
        updated = await session.get(WishItem, wish_id)
        assert updated.scope == "personal"
        assert updated.shared_with is None

    # 小郁已看不到
    current_account_id.set("2")
    result = await wish_tool.ainvoke({"action": "list"})
    assert "意式咖啡机" not in result

    # 创建者把个人愿望重新共享给小郁，再通过空字符串取消共享
    current_account_id.set("1")
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": personal_id, "shared_with": "小郁"}
    )
    assert "仅共享给 2" in result
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": personal_id, "shared_with": ""}
    )
    assert "不共享" in result
    async with AsyncSession(test_engine) as session:
        reshared = await session.get(WishItem, personal_id)
        assert reshared.scope == "personal"
        assert reshared.shared_with is None

    # 个人愿望只传 scope=shared（没有共享成员）→ 报错
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": personal_id, "scope": "shared"}
    )
    assert "共享时需要" in result

    # 显式 scope=shared + shared_with → 指定共享
    result = await wish_tool.ainvoke(
        {
            "action": "update",
            "wish_id": personal_id,
            "scope": "shared",
            "shared_with": "小郁",
        }
    )
    assert "仅共享给 2" in result

    # 已共享时只传 scope=shared → 保留原共享成员
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": personal_id, "scope": "shared"}
    )
    assert "仅共享给 2" in result
    async with AsyncSession(test_engine) as session:
        kept = await session.get(WishItem, personal_id)
        assert kept.scope == "shared"
        assert kept.shared_with == '["2"]'

    # 已共享时 scope=shared + 空 shared_with → 报错
    result = await wish_tool.ainvoke(
        {
            "action": "update",
            "wish_id": personal_id,
            "scope": "shared",
            "shared_with": "",
        }
    )
    assert "至少" in result

    # 创建者删除
    result = await wish_tool.ainvoke({"action": "delete", "wish_id": wish_id})
    assert "已删除愿望「意式咖啡机」" in result

    async with AsyncSession(test_engine) as session:
        assert await session.get(WishItem, wish_id) is None


@pytest.mark.asyncio
async def test_agent_wish_admin_update_validates_against_creator_group(
    wish_accounts, wish_tool_context
):
    """Agent：管理员代改他人愿望时按创建者所在组校验共享成员"""
    from backend.app.agent.context import (
        current_account_id,
        current_group_id,
        current_is_admin,
    )
    from backend.app.agent.tools import wish_tool

    result = await wish_tool.ainvoke({"action": "add", "title": "小塔的心愿"})
    assert "不共享" in result
    async with AsyncSession(test_engine) as session:
        wish = await session.scalar(select(WishItem).where(WishItem.title == "小塔的心愿"))
        wish_id = wish.id

    # 管理员 6（组 2）代小塔（组 1）修改：可以共享给创建者同组成员小郁
    current_account_id.set("6")
    current_group_id.set(2)
    current_is_admin.set(True)

    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "shared_with": "小郁"}
    )
    assert "仅共享给 2" in result
    async with AsyncSession(test_engine) as session:
        updated = await session.get(WishItem, wish_id)
        assert updated.scope == "shared"
        assert updated.shared_with == '["2"]'

    # 不能共享给管理员自己家庭组的成员（与创建者不同组）
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "shared_with": "4"}
    )
    assert "同组成员" in result

    # 管理员只改标题时保留原有共享成员
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "title": "管理员改的标题"}
    )
    assert "已更新愿望「管理员改的标题」" in result
    assert "仅共享给 2" in result
