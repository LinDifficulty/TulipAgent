"""消息通知测试 — 定时提醒扫描、通知接口与多账号隔离"""
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.account import Account
from backend.app.models.anniversary import Anniversary
from backend.app.models.event import Event
from backend.app.models.group import UserGroup
from backend.app.models.notification import Notification
from backend.app.models.task import Task
from backend.app.models.todo import Todo
from backend.app.services.notification_service import (
    SHANGHAI_TZ,
    create_notification,
    scan_reminders,
)
from sqlalchemy import select


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def notify_accounts(db_session: AsyncSession):
    """同组两个账号 + 外组账号"""
    db_session.add_all(
        [
            UserGroup(id=1, name="通知测试组"),
            UserGroup(id=2, name="另一个家庭"),
            Account(id=1, token="notify_user1", nickname="小塔", role="user", group_id=1),
            Account(id=2, token="notify_user2", nickname="小郁", role="user", group_id=1),
            Account(id=3, token="notify_outsider", nickname="路人", role="user", group_id=2),
        ]
    )
    await db_session.commit()
    return {"group_id": 1}


@pytest.mark.asyncio
async def test_event_reminder_notifies_creator_and_group_members(
    db_session: AsyncSession, notify_accounts
):
    """组内共享日程到达提醒时间时，创建者与同组成员都会收到通知且只提醒一次"""
    now = datetime(2026, 12, 19, 14, 25, tzinfo=SHANGHAI_TZ)
    start = datetime(2026, 12, 19, 14, 40)  # 15 分钟后开始，提前 30 分钟提醒
    shared_event = Event(
        title="项目周会",
        description="记得带电脑",
        start_time=start,
        remind_before=30,
        scope="shared",
        created_by="1",
        group_id=1,
    )
    personal_event = Event(
        title="私人约会",
        start_time=start,
        remind_before=30,
        scope="personal",
        created_by="1",
        group_id=None,
    )
    # 还没到提醒时间（提前 5 分钟）
    later_event = Event(
        title="晚饭",
        start_time=datetime(2026, 12, 19, 18, 0),
        remind_before=5,
        scope="shared",
        created_by="1",
        group_id=1,
    )
    db_session.add_all([shared_event, personal_event, later_event])
    await db_session.commit()

    counts = await scan_reminders(db_session, now=now)
    assert counts["event"] == 3  # 周会通知小塔+小郁(2)；私人约会只通知小塔(1)；晚饭未到时间

    rows = (await db_session.execute(select(Notification))).scalars().all()
    by_account = {row.account_id: row for row in rows if "项目周会" in row.title}
    assert set(by_account) == {1, 2}
    assert by_account[1].kind == "event"
    assert "15 分钟" in (by_account[1].body or "")
    assert "记得带电脑" in (by_account[1].body or "")
    assert '"module": "events"' in (by_account[1].link or "")

    private_rows = [row for row in rows if "私人约会" in row.title]
    assert [row.account_id for row in private_rows] == [1]
    assert all("晚饭" not in row.title for row in rows)

    # 再次扫描不会重复写入
    again = await scan_reminders(db_session, now=now + timedelta(seconds=30))
    assert sum(again.values()) == 0


@pytest.mark.asyncio
async def test_repeating_event_reminder_fires_each_day(
    db_session: AsyncSession, notify_accounts
):
    """daily 重复日程每天都会按规则生成当天提醒"""
    now = datetime(2026, 12, 19, 8, 0, tzinfo=SHANGHAI_TZ)
    event = Event(
        title="晨跑",
        start_time=datetime(2026, 12, 1, 8, 30),
        remind_before=30,
        repeat_rule="daily",
        scope="personal",
        created_by="1",
    )
    db_session.add(event)
    await db_session.commit()

    counts = await scan_reminders(db_session, now=now)
    assert counts["event"] == 1

    # 第二天同一时间再次提醒（dedupe_key 含日期）
    counts = await scan_reminders(db_session, now=now + timedelta(days=1))
    assert counts["event"] == 1
    rows = (await db_session.execute(select(Notification))).scalars().all()
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_daily_reminders_for_todo_task_anniversary(
    db_session: AsyncSession, notify_accounts
):
    """待办 / 工作任务 / 纪念日在 9 点后生成当天的通知"""
    morning = datetime(2026, 12, 19, 8, 30, tzinfo=SHANGHAI_TZ)
    after_nine = datetime(2026, 12, 19, 9, 10, tzinfo=SHANGHAI_TZ)

    todo = Todo(
        title="交房租",
        due_date=date(2026, 12, 19),
        priority="high",
        scope="shared",
        created_by="1",
        group_id=1,
    )
    done_todo = Todo(
        title="已完成事项",
        due_date=date(2026, 12, 19),
        completed=True,
        scope="shared",
        created_by="1",
        group_id=1,
    )
    task_tomorrow = Task(
        content="写周报",
        start_date=date(2026, 12, 15),
        end_date=date(2026, 12, 20),
        priority="high",
        progress=40,
        scope="personal",
        created_by="2",
    )
    task_done = Task(
        content="已交付任务",
        start_date=date(2026, 12, 15),
        end_date=date(2026, 12, 20),
        progress=100,
        scope="personal",
        created_by="2",
    )
    today_anniversary = Anniversary(
        title="在一起纪念日",
        date=date(2025, 12, 19),
        repeat_rule="yearly",
        scope="shared",
        created_by="1",
        group_id=1,
    )
    soon_anniversary = Anniversary(
        title="生日",
        date=date(1999, 12, 22),
        repeat_rule="yearly",
        scope="personal",
        created_by="1",
    )
    db_session.add_all(
        [todo, done_todo, task_tomorrow, task_done, today_anniversary, soon_anniversary]
    )
    await db_session.commit()

    # 9 点前不提醒待办 / 任务 / 纪念日
    early = await scan_reminders(db_session, now=morning)
    assert early["todo"] == 0
    assert early["task"] == 0
    assert early["anniversary"] == 0

    counts = await scan_reminders(db_session, now=after_nine)
    assert counts["todo"] == 2  # 小塔 + 小郁
    assert counts["task"] == 1  # 仅创建者小郁
    assert counts["anniversary"] == 3  # 今天纪念日(2) + 生日提前3天(1)

    rows = (await db_session.execute(select(Notification))).scalars().all()
    titles = [(row.account_id, row.kind, row.title, row.body or "") for row in rows]
    assert any(
        account_id == 1 and kind == "todo" and "交房租" in body and "高优先级" in body
        for account_id, kind, _, body in titles
    )
    assert not any("已完成事项" in body for _, _, _, body in titles)
    assert any("写周报" in body and "进度 40%" in body for _, _, _, body in titles)
    assert not any("已交付任务" in body for _, _, _, body in titles)
    assert any("就是今天" in body for _, _, _, body in titles)
    assert any("还有 3 天" in body for _, _, _, body in titles)

    # 同一天重复扫描不重复提醒
    again = await scan_reminders(db_session, now=after_nine + timedelta(minutes=5))
    assert sum(again.values()) == 0


@pytest.mark.asyncio
async def test_notification_http_api(
    client: AsyncClient, db_session: AsyncSession, notify_accounts
):
    """通知接口：列表 / 未读数 / 已读 / 全部已读 / 清空已读 / 删除 / 跨账号隔离"""
    await create_notification(
        db_session, 1, kind="system", title="欢迎使用 TulipAgent", body="这是一条系统通知"
    )
    await create_notification(
        db_session,
        1,
        kind="event",
        title="日程提醒：周会",
        link={"tab": "work", "module": "events"},
        dedupe_key="event:99:202612191400",
    )
    await create_notification(db_session, 2, kind="system", title="小郁的通知")
    await db_session.commit()

    resp = await client.get("/api/notifications/", headers=auth("notify_user1"))
    assert resp.status_code == 200
    data = resp.json()
    assert {item["title"] for item in data} == {"欢迎使用 TulipAgent", "日程提醒：周会"}
    assert all(item["read"] is False for item in data)
    event_item = next(item for item in data if item["kind"] == "event")
    assert event_item["link"] == {"tab": "work", "module": "events"}
    assert event_item["created_at"].endswith(("Z", "+00:00"))

    resp = await client.get("/api/notifications/unread-count", headers=auth("notify_user1"))
    assert resp.json() == {"count": 2}

    # 小郁看不到小塔的通知，也不能操作
    resp = await client.get("/api/notifications/", headers=auth("notify_user2"))
    assert [item["title"] for item in resp.json()] == ["小郁的通知"]
    resp = await client.post(
        f"/api/notifications/{event_item['id']}/read", headers=auth("notify_user2")
    )
    assert resp.status_code == 404
    resp = await client.delete(
        f"/api/notifications/{event_item['id']}", headers=auth("notify_user2")
    )
    assert resp.status_code == 404

    # 标记单条已读
    resp = await client.post(
        f"/api/notifications/{event_item['id']}/read", headers=auth("notify_user1")
    )
    assert resp.status_code == 200
    assert resp.json()["read"] is True
    resp = await client.get("/api/notifications/unread-count", headers=auth("notify_user1"))
    assert resp.json() == {"count": 1}

    # 未读筛选
    resp = await client.get(
        "/api/notifications/?unread_only=true", headers=auth("notify_user1")
    )
    assert [item["title"] for item in resp.json()] == ["欢迎使用 TulipAgent"]

    # 全部已读
    resp = await client.post("/api/notifications/read-all", headers=auth("notify_user1"))
    assert resp.json() == {"updated": 1}
    resp = await client.get("/api/notifications/unread-count", headers=auth("notify_user1"))
    assert resp.json() == {"count": 0}

    # 清空已读
    resp = await client.delete("/api/notifications/read", headers=auth("notify_user1"))
    assert resp.json() == {"deleted": 2}
    resp = await client.get("/api/notifications/", headers=auth("notify_user1"))
    assert resp.json() == []


@pytest.mark.asyncio
async def test_create_notification_dedupe(
    db_session: AsyncSession, notify_accounts
):
    """相同账号 + dedupe_key 只生成一条；不同账号可以分别生成"""
    first = await create_notification(
        db_session, 1, kind="event", title="提醒", dedupe_key="event:1:20261219"
    )
    second = await create_notification(
        db_session, 1, kind="event", title="提醒", dedupe_key="event:1:20261219"
    )
    other = await create_notification(
        db_session, 2, kind="event", title="提醒", dedupe_key="event:1:20261219"
    )
    await db_session.commit()
    assert first is not None
    assert second is None
    assert other is not None
    rows = (await db_session.execute(select(Notification))).scalars().all()
    assert len(rows) == 2
    assert rows[0].created_at is not None
    assert rows[0].read_at is None
