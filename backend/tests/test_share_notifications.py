"""新增加共享通知测试 — 创建 / 修改共享范围时通知新增可见成员"""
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
from backend.app.models.notification import Notification

TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def share_accounts(db_session: AsyncSession):
    """同组三个账号（其中一个停用）、外组账号、外组管理员"""
    db_session.add_all(
        [
            UserGroup(id=1, name="共享通知组"),
            UserGroup(id=2, name="另一个家庭"),
            Account(id=1, token="share_u1", nickname="小塔", role="user", group_id=1),
            Account(id=2, token="share_u2", nickname="小郁", role="user", group_id=1),
            Account(id=3, token="share_u3", nickname="小满", role="user", group_id=1),
            Account(id=4, token="share_outsider", nickname="路人", role="user", group_id=2),
            Account(
                id=5,
                token="share_disabled",
                nickname="停用",
                role="user",
                group_id=1,
                is_active=False,
            ),
            Account(id=6, token="share_admin", nickname="管理员", role="admin", group_id=2),
        ]
    )
    await db_session.commit()
    return {"group_id": 1}


async def notifications_for(client: AsyncClient, token: str) -> list[dict]:
    resp = await client.get("/api/notifications/", headers=auth(token))
    assert resp.status_code == 200, resp.text
    return resp.json()


# ==================== 创建时共享 ====================

CREATE_CASES = [
    (
        "event",
        "/api/events/",
        {
            "title": "项目周会",
            "start_time": "2026-12-20 10:00",
            "scope": "shared",
            "shared_with": ["2"],
        },
        "日程",
        "events",
        "项目周会",
    ),
    (
        "todo",
        "/api/todos/",
        {"title": "交房租", "scope": "shared", "shared_with": ["2"]},
        "待办",
        "todos",
        "交房租",
    ),
    (
        "anniversary",
        "/api/anniversaries/",
        {
            "title": "在一起纪念日",
            "date": "2025-12-19",
            "scope": "shared",
            "shared_with": ["2"],
        },
        "纪念日",
        "anniversaries",
        "在一起纪念日",
    ),
    (
        "task",
        "/api/tasks/",
        {"content": "写周报", "scope": "shared", "shared_with": ["2"]},
        "工作任务",
        "tasks",
        "写周报",
    ),
    (
        "shopping",
        "/api/shopping/",
        {"name": "牛奶", "scope": "shared", "shared_with": ["2"]},
        "购物清单",
        "shopping",
        "牛奶",
    ),
    (
        "rental",
        "/api/rentals/readings",
        {
            "reading_date": "2026-12-19",
            "electricity_reading": 100,
            "cold_water_reading": 10,
            "hot_water_reading": 5,
            "scope": "shared",
            "shared_with": ["2"],
        },
        "水电抄表",
        "rentals",
        "2026-12-19 水电抄表",
    ),
    (
        "wish",
        "/api/wishes/",
        {"title": "围巾", "shared_with": ["2"]},
        "愿望",
        "wishes",
        "围巾",
    ),
    (
        "menu",
        "/api/menu/orders",
        {
            "title": "周五晚餐",
            "items": [{"dish_name": "番茄炒蛋"}],
            "scope": "shared",
            "shared_with": ["2"],
        },
        "菜单",
        "menu",
        "周五晚餐",
    ),
]


@pytest.mark.parametrize(
    "domain,url,payload,label,module,body_text", CREATE_CASES
)
@pytest.mark.asyncio
async def test_targeted_create_notifies_only_target(
    client: AsyncClient,
    share_accounts,
    domain,
    url,
    payload,
    label,
    module,
    body_text,
):
    """创建时指定共享给某人：只通知被指定且启用的成员"""
    resp = await client.post(url, json=payload, headers=auth("share_u1"))
    assert resp.status_code == 200, resp.text

    items = await notifications_for(client, "share_u2")
    assert len(items) == 1
    notification = items[0]
    assert notification["kind"] == "share"
    assert notification["title"] == f"共享提醒：小塔与你共享了{label}"
    assert notification["body"] == body_text
    assert notification["link"] == {"tab": "work", "module": module}
    assert notification["read"] is False

    # 创建者、未被指定的同组成员、外组账号都不应收到通知
    for token in ("share_u1", "share_u3", "share_outsider"):
        assert await notifications_for(client, token) == []


@pytest.mark.asyncio
async def test_group_shared_create_notifies_active_group_members(
    client: AsyncClient, db_session: AsyncSession, share_accounts
):
    """组内共享（未指定成员）：通知同组其他启用成员，不通知停用账号和创建者"""
    resp = await client.post(
        "/api/todos/",
        json={"title": "家庭大扫除", "scope": "shared"},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text

    for token in ("share_u2", "share_u3"):
        items = await notifications_for(client, token)
        assert len(items) == 1
        assert items[0]["title"] == "共享提醒：小塔与你共享了待办"
        assert items[0]["body"] == "家庭大扫除"
        assert items[0]["link"] == {"tab": "work", "module": "todos"}

    assert await notifications_for(client, "share_u1") == []
    assert await notifications_for(client, "share_outsider") == []

    disabled_rows = (
        await db_session.execute(
            select(Notification).where(Notification.account_id == 5)
        )
    ).scalars().all()
    assert disabled_rows == []


@pytest.mark.asyncio
async def test_personal_create_does_not_notify(client: AsyncClient, share_accounts):
    """个人数据不产生共享通知"""
    resp = await client.post(
        "/api/todos/",
        json={"title": "个人秘密", "scope": "personal"},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    for token in ("share_u2", "share_u3", "share_outsider"):
        assert await notifications_for(client, token) == []


@pytest.mark.asyncio
async def test_shared_with_invalid_or_inactive_ids_is_ignored(
    client: AsyncClient, db_session: AsyncSession, share_accounts
):
    """指定共享里混入停用/不存在的账号时忽略它们，不写孤儿通知"""
    resp = await client.post(
        "/api/todos/",
        json={"title": "无效成员", "scope": "shared", "shared_with": ["5", "99"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text

    rows = (await db_session.execute(select(Notification))).scalars().all()
    assert rows == []


UPDATE_CASES = [
    (
        "/api/events/",
        {
            "title": "周末爬山",
            "start_time": "2026-12-21 09:00",
            "scope": "personal",
        },
        "/api/events/{id}",
        "日程",
        "events",
        "周末爬山",
    ),
    (
        "/api/todos/",
        {"title": "续费宽带", "scope": "personal"},
        "/api/todos/{id}",
        "待办",
        "todos",
        "续费宽带",
    ),
    (
        "/api/anniversaries/",
        {"title": "相识纪念日", "date": "2024-12-20", "scope": "personal"},
        "/api/anniversaries/{id}",
        "纪念日",
        "anniversaries",
        "相识纪念日",
    ),
    (
        "/api/tasks/",
        {"content": "整理季度复盘", "scope": "personal"},
        "/api/tasks/{id}",
        "工作任务",
        "tasks",
        "整理季度复盘",
    ),
    (
        "/api/shopping/",
        {"name": "洗衣液", "scope": "personal"},
        "/api/shopping/{id}",
        "购物清单",
        "shopping",
        "洗衣液",
    ),
    (
        "/api/rentals/readings",
        {
            "reading_date": "2026-12-20",
            "electricity_reading": 120,
            "cold_water_reading": 12,
            "hot_water_reading": 6,
            "scope": "personal",
        },
        "/api/rentals/readings/{id}",
        "水电抄表",
        "rentals",
        "2026-12-20 水电抄表",
    ),
]


@pytest.mark.parametrize(
    "create_url,create_payload,update_url,label,module,body_text", UPDATE_CASES
)
@pytest.mark.asyncio
async def test_update_sharing_then_notifies_target(
    client: AsyncClient,
    share_accounts,
    create_url,
    create_payload,
    update_url,
    label,
    module,
    body_text,
):
    """个人 → 指定共享（PUT）同样触发共享通知，覆盖各领域更新接口"""
    created = await client.post(
        create_url, json=create_payload, headers=auth("share_u1")
    )
    assert created.status_code == 200, created.text
    item_id = created.json()["id"]

    resp = await client.put(
        update_url.format(id=item_id),
        json={"shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text

    items = await notifications_for(client, "share_u2")
    assert len(items) == 1
    assert items[0]["kind"] == "share"
    assert items[0]["title"] == f"共享提醒：小塔与你共享了{label}"
    assert items[0]["body"] == body_text
    assert items[0]["link"] == {"tab": "work", "module": module}


# ==================== 修改共享范围 ====================

@pytest.mark.asyncio
async def test_update_notifies_only_newly_added_members(
    client: AsyncClient, share_accounts
):
    """编辑共享范围：只有新增的成员会收到通知，重复保存 / 改标题 / 移除成员不重复通知"""
    created = await client.post(
        "/api/todos/",
        json={"title": "一起买菜", "scope": "personal"},
        headers=auth("share_u1"),
    )
    todo_id = created.json()["id"]

    # 个人 → 指定共享给成员 2
    resp = await client.put(
        f"/api/todos/{todo_id}",
        json={"shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    assert len(await notifications_for(client, "share_u2")) == 1
    assert await notifications_for(client, "share_u3") == []

    # 相同的共享范围再保存一次：不重复通知
    await client.put(
        f"/api/todos/{todo_id}",
        json={"shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    assert len(await notifications_for(client, "share_u2")) == 1

    # 追加成员 3：只通知成员 3
    await client.put(
        f"/api/todos/{todo_id}",
        json={"shared_with": ["2", "3"]},
        headers=auth("share_u1"),
    )
    assert len(await notifications_for(client, "share_u2")) == 1
    assert len(await notifications_for(client, "share_u3")) == 1

    # 只改标题：不产生通知
    await client.put(
        f"/api/todos/{todo_id}",
        json={"title": "一起买菜（周末）"},
        headers=auth("share_u1"),
    )
    assert len(await notifications_for(client, "share_u2")) == 1
    assert len(await notifications_for(client, "share_u3")) == 1

    # 移除成员 2：不产生通知
    await client.put(
        f"/api/todos/{todo_id}",
        json={"shared_with": ["3"]},
        headers=auth("share_u1"),
    )
    assert len(await notifications_for(client, "share_u2")) == 1
    assert len(await notifications_for(client, "share_u3")) == 1


@pytest.mark.asyncio
async def test_re_adding_removed_member_notifies_again(
    client: AsyncClient, share_accounts
):
    """移除后再次共享给同一成员：视为新的共享，不靠静态去重键压制"""
    created = await client.post(
        "/api/todos/",
        json={"title": "电影票", "scope": "shared", "shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    todo_id = created.json()["id"]
    assert len(await notifications_for(client, "share_u2")) == 1

    await client.put(
        f"/api/todos/{todo_id}",
        json={"scope": "personal"},
        headers=auth("share_u1"),
    )
    assert len(await notifications_for(client, "share_u2")) == 1

    await client.put(
        f"/api/todos/{todo_id}",
        json={"scope": "shared", "shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    items = await notifications_for(client, "share_u2")
    assert len(items) == 2
    assert all(item["kind"] == "share" for item in items)


@pytest.mark.asyncio
async def test_notification_failure_does_not_break_create(
    client: AsyncClient, share_accounts, monkeypatch
):
    """共享通知写入失败只记录日志，主数据仍然保存成功（SAVEPOINT 隔离）"""
    import backend.app.services.notification_service as notification_service

    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(notification_service, "create_notification", boom)

    resp = await client.post(
        "/api/todos/",
        json={"title": "失败也不影响", "scope": "shared", "shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["title"] == "失败也不影响"

    todos = (
        await client.get("/api/todos/", headers=auth("share_u1"))
    ).json()
    assert any(todo["title"] == "失败也不影响" for todo in todos)
    assert await notifications_for(client, "share_u2") == []


@pytest.mark.asyncio
async def test_personal_to_group_shared_notifies_group_members(
    client: AsyncClient, share_accounts
):
    """个人 → 组内共享：同组其他启用成员收到通知"""
    created = await client.post(
        "/api/todos/",
        json={"title": "周末计划", "scope": "personal"},
        headers=auth("share_u1"),
    )
    todo_id = created.json()["id"]

    resp = await client.put(
        f"/api/todos/{todo_id}",
        json={"scope": "shared"},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text

    for token in ("share_u2", "share_u3"):
        items = await notifications_for(client, token)
        assert len(items) == 1
        assert items[0]["body"] == "周末计划"


@pytest.mark.asyncio
async def test_targeted_to_group_notifies_only_new_members(
    client: AsyncClient, share_accounts
):
    """指定共享 → 组内共享：原本已可见的成员不重复通知，只通知新增可见成员"""
    created = await client.post(
        "/api/todos/",
        json={"title": "看电影", "scope": "shared", "shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    todo_id = created.json()["id"]
    assert len(await notifications_for(client, "share_u2")) == 1

    resp = await client.put(
        f"/api/todos/{todo_id}",
        json={"scope": "shared", "shared_with": []},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text

    assert len(await notifications_for(client, "share_u2")) == 1
    items_u3 = await notifications_for(client, "share_u3")
    assert len(items_u3) == 1
    assert items_u3[0]["body"] == "看电影"


@pytest.mark.asyncio
async def test_admin_update_excludes_actor_and_creator(
    client: AsyncClient, db_session: AsyncSession, share_accounts
):
    """管理员代改共享范围：只通知新成员，不通知管理员自己和创建者"""
    created = await client.post(
        "/api/todos/",
        json={"title": "报销单", "scope": "personal"},
        headers=auth("share_u1"),
    )
    todo_id = created.json()["id"]

    resp = await client.put(
        f"/api/todos/{todo_id}",
        json={"shared_with": ["2", "6"]},
        headers=auth("share_admin"),
    )
    assert resp.status_code == 200, resp.text

    assert len(await notifications_for(client, "share_u2")) == 1
    assert await notifications_for(client, "share_u1") == []
    admin_rows = (
        await db_session.execute(
            select(Notification).where(Notification.account_id == 6)
        )
    ).scalars().all()
    assert admin_rows == []


@pytest.mark.asyncio
async def test_wish_update_notifies_new_target_only(
    client: AsyncClient, share_accounts
):
    """愿望清单追加共享成员：只通知新增成员"""
    created = await client.post(
        "/api/wishes/",
        json={"title": "机械键盘", "shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    wish_id = created.json()["id"]
    assert len(await notifications_for(client, "share_u2")) == 1

    resp = await client.put(
        f"/api/wishes/{wish_id}",
        json={"shared_with": ["2", "3"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    assert len(await notifications_for(client, "share_u2")) == 1
    items_u3 = await notifications_for(client, "share_u3")
    assert len(items_u3) == 1
    assert items_u3[0]["title"] == "共享提醒：小塔与你共享了愿望"
    assert items_u3[0]["link"] == {"tab": "work", "module": "wishes"}


@pytest.mark.asyncio
async def test_wish_default_personal_then_shared_notifies(client: AsyncClient, share_accounts):
    """愿望默认不共享：创建不通知；之后再指定共享才通知新增成员"""
    created = await client.post(
        "/api/wishes/", json={"title": "围巾"}, headers=auth("share_u1")
    )
    assert created.status_code == 200, created.text
    wish = created.json()
    assert wish["scope"] == "personal"
    assert wish["shared_with"] == []
    for token in ("share_u2", "share_u3", "share_u1"):
        assert await notifications_for(client, token) == []

    resp = await client.put(
        f"/api/wishes/{wish['id']}",
        json={"shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["scope"] == "shared"
    items_u2 = await notifications_for(client, "share_u2")
    assert len(items_u2) == 1
    assert items_u2[0]["title"] == "共享提醒：小塔与你共享了愿望"
    assert items_u2[0]["body"] == "围巾"
    assert await notifications_for(client, "share_u3") == []

    # 取消共享后不再通知；再次共享给新成员才通知该成员
    resp = await client.put(
        f"/api/wishes/{wish['id']}",
        json={"scope": "personal"},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    assert len(await notifications_for(client, "share_u2")) == 1
    resp = await client.put(
        f"/api/wishes/{wish['id']}",
        json={"shared_with": ["3"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text
    items_u3 = await notifications_for(client, "share_u3")
    assert len(items_u3) == 1
    assert items_u3[0]["body"] == "围巾"
    assert len(await notifications_for(client, "share_u2")) == 1


@pytest.mark.asyncio
async def test_menu_order_update_notifies_new_target(client: AsyncClient, share_accounts):
    """菜单记录修改共享范围：通知新加入的成员"""
    created = await client.post(
        "/api/menu/orders",
        json={
            "title": "周末菜单",
            "items": [{"dish_name": "番茄炒蛋"}],
            "scope": "personal",
        },
        headers=auth("share_u1"),
    )
    assert created.status_code == 200, created.text
    order_id = created.json()["id"]

    resp = await client.put(
        f"/api/menu/orders/{order_id}",
        json={"shared_with": ["2"]},
        headers=auth("share_u1"),
    )
    assert resp.status_code == 200, resp.text

    items = await notifications_for(client, "share_u2")
    assert len(items) == 1
    assert items[0]["title"] == "共享提醒：小塔与你共享了菜单"
    assert items[0]["body"] == "周末菜单"
    assert items[0]["link"] == {"tab": "work", "module": "menu"}


# ==================== Agent 工具路径 ====================

@pytest.fixture
async def tool_share_context(db_session: AsyncSession, monkeypatch):
    """把 Agent 工具切到测试库，当前账号为组内用户小塔（id=1）"""
    import backend.app.agent.tools as agent_tools

    db_session.add_all(
        [
            UserGroup(id=1, name="工具共享组"),
            Account(id=1, token="tool_u1", nickname="工具人", role="user", group_id=1),
            Account(id=2, token="tool_u2", nickname="工具伴侣", role="user", group_id=1),
            Account(id=3, token="tool_u3", nickname="工具家人", role="user", group_id=1),
        ]
    )
    await db_session.commit()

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


async def tool_notifications(account_id: int) -> list[Notification]:
    async with AsyncSession(test_engine) as session:
        result = await session.execute(
            select(Notification)
            .where(Notification.account_id == account_id)
            .order_by(Notification.id)
        )
        return list(result.scalars().all())


@pytest.mark.asyncio
async def test_todo_tool_add_and_update_notify_new_members(tool_share_context):
    """Agent 通过 todo_tool 指定共享 / 追加共享成员时同样通知"""
    from backend.app.agent.tools import todo_tool

    result = await todo_tool.ainvoke(
        {
            "action": "add",
            "title": "给猫买粮",
            "shared_with": "2",
        }
    )
    assert "已添加待办" in result

    rows_u2 = await tool_notifications(2)
    assert len(rows_u2) == 1
    assert rows_u2[0].kind == "share"
    assert rows_u2[0].title == "共享提醒：工具人与你共享了待办"
    assert rows_u2[0].body == "给猫买粮"
    assert await tool_notifications(1) == []
    assert await tool_notifications(3) == []

    async with AsyncSession(test_engine) as session:
        from backend.app.models.todo import Todo

        todo = await session.scalar(select(Todo).where(Todo.title == "给猫买粮"))
        todo_id = todo.id

    result = await todo_tool.ainvoke(
        {"action": "update", "todo_id": todo_id, "shared_with": "2,3"}
    )
    assert "已更新待办" in result
    assert len(await tool_notifications(2)) == 1
    rows_u3 = await tool_notifications(3)
    assert len(rows_u3) == 1
    assert rows_u3[0].body == "给猫买粮"


@pytest.mark.asyncio
async def test_todo_tool_scan_notifies_target(tool_share_context, monkeypatch):
    """Agent 拍照录入待办时按 shared_with 通知新增成员，多条合并为一条通知"""
    import backend.app.agent.tools as agent_tools
    from backend.app.agent.tools import todo_tool

    async def fake_scan(*args, **kwargs):
        return (
            [
                {
                    "title": "照片里的待办",
                    "description": None,
                    "due_date": None,
                    "priority": None,
                },
                {
                    "title": "照片里的第二件事",
                    "description": None,
                    "due_date": None,
                    "priority": None,
                },
            ],
            [],
            None,
        )

    monkeypatch.setattr(agent_tools, "_scan_domain_photos", fake_scan)

    result = await todo_tool.ainvoke(
        {"action": "scan", "shared_with": "2"}
    )
    assert "照片里的待办" in result

    rows_u2 = await tool_notifications(2)
    assert len(rows_u2) == 1
    assert rows_u2[0].title == "共享提醒：工具人与你共享了 2 个待办"
    assert rows_u2[0].body == "照片里的待办、照片里的第二件事"
    assert rows_u2[0].link == '{"tab": "work", "module": "todos"}'


@pytest.mark.asyncio
async def test_schedule_wish_and_menu_tools_notify_targets(tool_share_context):
    """日程 / 愿望 / 菜单的 Agent 创建路径都会写入共享通知"""
    from backend.app.agent.tools import menu_tool, schedule_tool, wish_tool

    event_result = await schedule_tool.ainvoke(
        {
            "action": "create",
            "title": "一起看展",
            "start_time": "2026-12-21 14:00",
            "shared_with": "2",
        }
    )
    assert "已创建事件" in event_result

    wish_result = await wish_tool.ainvoke(
        {"action": "add", "title": "新耳机", "shared_with": "2"}
    )
    assert "已添加愿望" in wish_result

    order_result = await menu_tool.ainvoke(
        {
            "action": "create_order",
            "title": "周日晚餐",
            "items": [{"dish_name": "番茄炒蛋"}],
            "shared_with": "2",
        }
    )
    assert "已生成菜单" in order_result

    rows_u2 = await tool_notifications(2)
    assert [row.body for row in rows_u2] == ["一起看展", "新耳机", "周日晚餐"]
    assert [row.title for row in rows_u2] == [
        "共享提醒：工具人与你共享了日程",
        "共享提醒：工具人与你共享了愿望",
        "共享提醒：工具人与你共享了菜单",
    ]
    assert [row.link for row in rows_u2] == [
        '{"tab": "work", "module": "events"}',
        '{"tab": "work", "module": "wishes"}',
        '{"tab": "work", "module": "menu"}',
    ]


@pytest.mark.asyncio
async def test_wish_tool_default_personal_notifies_nothing_then_share_notifies(
    tool_share_context,
):
    """Agent：愿望默认不共享不产生通知；之后指定共享只通知新增可见成员"""
    from backend.app.agent.tools import wish_tool
    from backend.app.models.wish import WishItem

    result = await wish_tool.ainvoke({"action": "add", "title": "默认个人愿望"})
    assert "不共享" in result
    for account_id in (1, 2, 3):
        assert await tool_notifications(account_id) == []

    async with AsyncSession(test_engine) as session:
        wish = await session.scalar(
            select(WishItem).where(WishItem.title == "默认个人愿望")
        )
        wish_id = wish.id

    # 改为共享给小郁 → 只通知小郁
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "shared_with": "2"}
    )
    assert "仅共享给 2" in result
    rows_u2 = await tool_notifications(2)
    assert len(rows_u2) == 1
    assert rows_u2[0].title == "共享提醒：工具人与你共享了愿望"
    assert rows_u2[0].body == "默认个人愿望"
    assert rows_u2[0].link == '{"tab": "work", "module": "wishes"}'
    assert await tool_notifications(1) == []
    assert await tool_notifications(3) == []

    # 追加共享成员 → 只通知新增的小满（3），不重复通知小郁
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "shared_with": "2,3"}
    )
    assert "仅共享给 2、3" in result
    assert len(await tool_notifications(2)) == 1
    rows_u3 = await tool_notifications(3)
    assert len(rows_u3) == 1
    assert rows_u3[0].body == "默认个人愿望"

    # 取消共享 → 不产生新通知
    result = await wish_tool.ainvoke(
        {"action": "update", "wish_id": wish_id, "scope": "personal"}
    )
    assert "不共享" in result
    assert len(await tool_notifications(2)) == 1
    assert len(await tool_notifications(3)) == 1
