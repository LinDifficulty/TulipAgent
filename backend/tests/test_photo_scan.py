"""各领域拍照录入（scan 动作）测试"""
from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.agent.context import (
    current_account_id,
    current_attachment_ids,
    current_group_id,
    current_is_admin,
)
from backend.app.models.account import Account
from backend.app.models.anniversary import Anniversary
from backend.app.models.chat_attachment import ChatAttachment
from backend.app.models.dish import Dish
from backend.app.models.event import Event
from backend.app.models.group import UserGroup
from backend.app.models.package import Package
from backend.app.models.shopping import ShoppingItem
from backend.app.models.task import Task
from backend.app.models.todo import Todo
from backend.app.models.work_log import WorkLog
from backend.app.services import photo_scan_service
from backend.app.services.vision_utils import ImageJsonResult

TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


@pytest.fixture
async def photo_context(db_session, monkeypatch):
    """切到测试库并设置管理员账户上下文"""
    import backend.app.agent.tools as agent_tools

    db_session.add(UserGroup(id=1, name="拍照录入测试组"))
    db_session.add(
        Account(
            id=1,
            token="photo_token",
            nickname="拍照测试",
            role="admin",
            group_id=1,
        )
    )
    await db_session.commit()

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    current_account_id.set("1")
    current_group_id.set(1)
    current_is_admin.set(True)
    current_attachment_ids.set(())
    yield agent_tools
    current_account_id.set(None)
    current_group_id.set(None)
    current_is_admin.set(False)
    current_attachment_ids.set(())


async def _add_photo(db_session, attachment_id: int, filename: str) -> None:
    db_session.add(
        ChatAttachment(
            id=attachment_id,
            account_id=1,
            filename=filename,
            stored_name=f"chat/{attachment_id}.jpg",
            url=f"/files/chat/{attachment_id}.jpg",
            mime_type="image/jpeg",
            size=1024,
            kind="image",
        )
    )
    await db_session.commit()


def _fake_vision(payload: dict):
    """替代真实视觉模型，直接返回预设 JSON"""

    async def fake_request(att, prompt):
        return ImageJsonResult(payload=payload)

    return fake_request


@pytest.mark.asyncio
async def test_package_scan_adds_package(photo_context, db_session, monkeypatch):
    from backend.app.agent.tools import package_tool

    await _add_photo(db_session, 101, "快递面单.jpg")
    current_attachment_ids.set((101,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "packages": [
                    {
                        "tracking_number": "SF 1234 5678 90",
                        "item_name": "键盘",
                        "phone": "13800000000",
                        "carrier": "顺丰",
                    }
                ]
            }
        ),
    )

    async def fake_detect(number):
        return "shunfeng", "顺丰速运"

    async def fake_refresh(code, number, phone):
        return {"status": "运输中", "last_update": "已揽收", "tracking_info": []}

    monkeypatch.setattr(photo_context, "detect_carrier", fake_detect)
    monkeypatch.setattr(photo_context, "refresh_package_status", fake_refresh)

    result = await package_tool.ainvoke({"action": "scan"})

    assert "已从照片录入 1 个快递" in result
    async with AsyncSession(test_engine) as session:
        package = await session.scalar(select(Package))
        assert package.tracking_number == "SF1234567890"
        assert package.item_name == "键盘"
        assert package.phone == "13800000000"
        assert package.carrier_name == "顺丰速运"


@pytest.mark.asyncio
async def test_todo_scan_adds_and_skips_duplicates(
    photo_context, db_session, monkeypatch
):
    from backend.app.agent.tools import todo_tool

    db_session.add(
        Todo(title="取快递", created_by="1", group_id=1)
    )
    await db_session.commit()
    await _add_photo(db_session, 102, "待办清单.jpg")
    current_attachment_ids.set((102,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "todos": [
                    {"title": "取快递", "description": None, "due_date": None},
                    {
                        "title": "交电费",
                        "description": "本月 20 号前",
                        "due_date": "2026-12-20",
                        "priority": "high",
                    },
                ]
            }
        ),
    )

    result = await todo_tool.ainvoke({"action": "scan"})

    assert "已从照片添加 1 个待办" in result
    assert "已在清单中" in result
    async with AsyncSession(test_engine) as session:
        todos = (await session.execute(select(Todo))).scalars().all()
        titles = {todo.title for todo in todos}
        assert titles == {"取快递", "交电费"}
        new_todo = next(todo for todo in todos if todo.title == "交电费")
        assert new_todo.due_date == date(2026, 12, 20)
        assert new_todo.priority == "high"


@pytest.mark.asyncio
async def test_shopping_scan_adds_and_skips_duplicates(
    photo_context, db_session, monkeypatch
):
    from backend.app.agent.tools import shopping_tool

    db_session.add(
        ShoppingItem(name="鸡蛋", created_by="1", group_id=1)
    )
    await db_session.commit()
    await _add_photo(db_session, 103, "购物清单.jpg")
    current_attachment_ids.set((103,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "items": [
                    {"name": "鸡蛋", "notes": None, "category": "offline"},
                    {"name": "牛奶", "notes": "2 盒", "category": "online"},
                ]
            }
        ),
    )

    result = await shopping_tool.ainvoke({"action": "scan"})

    assert "已从照片添加 1 项购物清单" in result
    assert "已存在" in result
    async with AsyncSession(test_engine) as session:
        items = (await session.execute(select(ShoppingItem))).scalars().all()
        names = {item.name for item in items}
        assert names == {"鸡蛋", "牛奶"}
        milk = next(item for item in items if item.name == "牛奶")
        assert milk.notes == "2 盒"
        assert milk.category == "online"


@pytest.mark.asyncio
async def test_schedule_scan_creates_timed_and_all_day_events(
    photo_context, db_session, monkeypatch
):
    from backend.app.agent.tools import schedule_tool

    await _add_photo(db_session, 104, "门票.jpg")
    current_attachment_ids.set((104,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "events": [
                    {
                        "title": "音乐会",
                        "date": "2026-12-20",
                        "start_time": "19:30",
                        "end_time": "21:30",
                        "location": "大剧院",
                        "description": "座位 A12",
                    },
                    {
                        "title": "体检",
                        "date": "2026-12-22",
                        "start_time": None,
                        "end_time": None,
                        "location": "市医院",
                        "description": None,
                    },
                ]
            }
        ),
    )

    result = await schedule_tool.ainvoke({"action": "scan"})

    assert "已从照片录入 2 个日程" in result
    async with AsyncSession(test_engine) as session:
        events = (await session.execute(select(Event))).scalars().all()
        by_title = {event.title: event for event in events}
        concert = by_title["音乐会"]
        assert concert.start_time == datetime(2026, 12, 20, 19, 30)
        assert concert.end_time == datetime(2026, 12, 20, 21, 30)
        assert concert.all_day is False
        assert "地点：大剧院" in (concert.description or "")

        checkup = by_title["体检"]
        assert checkup.all_day is True
        assert checkup.start_time == datetime(2026, 12, 22, 0, 0)


@pytest.mark.asyncio
async def test_work_log_scan_merges_same_day_and_skips_duplicate(
    photo_context, db_session, monkeypatch
):
    from backend.app.agent.tools import work_log_tool

    await _add_photo(db_session, 105, "日报.jpg")
    current_attachment_ids.set((105,))
    payload = {
        "entries": [
            {"content": "完成登录模块联调"},
            {"content": "修复导出报表的格式问题"},
        ]
    }
    monkeypatch.setattr(
        photo_scan_service, "request_image_json", _fake_vision(payload)
    )

    result = await work_log_tool.ainvoke(
        {"action": "scan", "log_date": "2026-12-05"}
    )
    assert "已从照片记录 2 条工作内容" in result

    second = await work_log_tool.ainvoke(
        {"action": "scan", "log_date": "2026-12-05"}
    )
    assert "已在当天日志中" in second

    async with AsyncSession(test_engine) as session:
        work_log = await session.scalar(
            select(WorkLog).where(WorkLog.log_date == date(2026, 12, 5))
        )
        assert work_log is not None
        import json

        contents = json.loads(work_log.content)
        assert len(contents) == 2
        assert [item["content"] for item in contents] == [
            "完成登录模块联调",
            "修复导出报表的格式问题",
        ]


@pytest.mark.asyncio
async def test_task_scan_creates_tasks(photo_context, db_session, monkeypatch):
    from backend.app.agent.tools import task_tool

    await _add_photo(db_session, 106, "任务看板.jpg")
    current_attachment_ids.set((106,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "tasks": [
                    {
                        "content": "完成接口文档",
                        "start_date": "2026-12-06",
                        "end_date": "2026-12-10",
                        "priority": "high",
                    },
                    {
                        "content": "整理测试用例",
                        "start_date": None,
                        "end_date": None,
                        "priority": None,
                    },
                ]
            }
        ),
    )

    result = await task_tool.ainvoke({"action": "scan"})

    assert "已从照片创建 2 个工作任务" in result
    async with AsyncSession(test_engine) as session:
        tasks = (await session.execute(select(Task))).scalars().all()
        by_content = {task.content: task for task in tasks}
        document_task = by_content["完成接口文档"]
        assert document_task.start_date == date(2026, 12, 6)
        assert document_task.end_date == date(2026, 12, 10)
        assert document_task.priority == "high"
        test_case_task = by_content["整理测试用例"]
        from backend.app.agent.tools import _today_shanghai

        assert test_case_task.start_date == _today_shanghai()
        assert test_case_task.priority == "medium"


@pytest.mark.asyncio
async def test_menu_scan_adds_dish_with_photo(
    photo_context, db_session, monkeypatch
):
    from backend.app.agent.tools import menu_tool

    await _add_photo(db_session, 107, "红烧肉.jpg")
    current_attachment_ids.set((107,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "dish": {
                    "name": "红烧肉",
                    "category": "meat",
                    "description": "肥而不腻",
                    "ingredients": "五花肉:500g,冰糖:20g",
                    "tags": "下饭,家常",
                }
            }
        ),
    )

    result = await menu_tool.ainvoke({"action": "scan"})

    assert "已从照片加入菜单库 1 道菜" in result
    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(select(Dish).where(Dish.name == "红烧肉"))
        assert dish is not None
        assert dish.image_url == "/files/chat/107.jpg"
        assert dish.category == "meat"
        assert "五花肉" in (dish.ingredients or "")

    second = await menu_tool.ainvoke({"action": "scan"})
    assert "菜单库已有" in second


@pytest.mark.asyncio
async def test_menu_scan_uses_user_name_when_vision_cannot_read_dish_name(
    photo_context, db_session, monkeypatch
):
    """主人说了菜名、照片里没有菜名时，以主人的说法为准并把照片作为菜品图片"""
    from backend.app.agent.tools import menu_tool

    await _add_photo(db_session, 109, "一盘菜.jpg")
    current_attachment_ids.set((109,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "dish": {
                    "name": None,
                    "category": "meat",
                    "description": None,
                    "ingredients": None,
                    "tags": None,
                }
            }
        ),
    )

    result = await menu_tool.ainvoke({"action": "scan", "name": "红烧肉"})

    assert "已从照片加入菜单库 1 道菜" in result
    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(select(Dish).where(Dish.name == "红烧肉"))
        assert dish is not None
        assert dish.image_url == "/files/chat/109.jpg"


@pytest.mark.asyncio
async def test_menu_scan_prefers_user_name_over_vision_guess(
    photo_context, db_session, monkeypatch
):
    """只有一张照片时，主人说的菜名优先于视觉模型的猜测"""
    from backend.app.agent.tools import menu_tool

    await _add_photo(db_session, 110, "一盘菜.jpg")
    current_attachment_ids.set((110,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "dish": {
                    "name": "糖醋里脊",
                    "category": "other",
                    "description": None,
                    "ingredients": None,
                    "tags": None,
                }
            }
        ),
    )

    result = await menu_tool.ainvoke({"action": "scan", "name": "红烧肉"})

    assert "已从照片加入菜单库 1 道菜" in result
    async with AsyncSession(test_engine) as session:
        names = (await session.execute(select(Dish.name))).scalars().all()
        assert names == ["红烧肉"]
        dish = await session.scalar(select(Dish).where(Dish.name == "红烧肉"))
        assert dish.image_url == "/files/chat/110.jpg"


@pytest.mark.asyncio
async def test_menu_scan_creates_dish_from_user_name_when_vision_returns_nothing(
    photo_context, db_session, monkeypatch
):
    """视觉模型完全没识别出菜品时，仍用主人的菜名 + 照片创建菜品"""
    from backend.app.agent.tools import menu_tool

    await _add_photo(db_session, 111, "清蒸鱼.jpg")
    current_attachment_ids.set((111,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision({"dish": None}),
    )

    result = await menu_tool.ainvoke({"action": "scan", "name": "清蒸鱼"})

    assert "已从照片加入菜单库 1 道菜" in result
    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(select(Dish).where(Dish.name == "清蒸鱼"))
        assert dish is not None
        assert dish.image_url == "/files/chat/111.jpg"


@pytest.mark.asyncio
async def test_menu_scan_without_user_name_skips_unnamed_dish(
    photo_context, db_session, monkeypatch
):
    """主人没说菜名、照片里也看不出菜名时，提示模型带上 name 重试"""
    from backend.app.agent.tools import menu_tool

    await _add_photo(db_session, 112, "一盘菜.jpg")
    current_attachment_ids.set((112,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision({"dish": {"name": None, "category": "other"}}),
    )

    result = await menu_tool.ainvoke({"action": "scan"})

    assert "看不出菜名" in result
    assert "name 参数再 scan" in result
    async with AsyncSession(test_engine) as session:
        assert (await session.execute(select(Dish))).scalars().all() == []


@pytest.mark.asyncio
async def test_anniversary_scan_only_accepts_gregorian_date(
    photo_context, db_session, monkeypatch
):
    from backend.app.agent.tools import anniversary_tool

    await _add_photo(db_session, 108, "生日邀请.jpg")
    current_attachment_ids.set((108,))
    monkeypatch.setattr(
        photo_scan_service,
        "request_image_json",
        _fake_vision(
            {
                "anniversaries": [
                    {
                        "title": "妈妈生日",
                        "date": "2026-12-25",
                        "repeat_rule": "yearly",
                        "description": None,
                    },
                    {
                        "title": "奶奶生日",
                        "date": None,
                        "repeat_rule": "yearly",
                        "description": "农历八月十五",
                    },
                ]
            }
        ),
    )

    result = await anniversary_tool.ainvoke({"action": "scan"})

    assert "已从照片录入 1 个纪念日" in result
    assert "没有明确的公历日期" in result
    async with AsyncSession(test_engine) as session:
        anniversaries = (
            await session.execute(select(Anniversary))
        ).scalars().all()
        assert len(anniversaries) == 1
        assert anniversaries[0].title == "妈妈生日"
        assert anniversaries[0].date == date(2026, 12, 25)
        assert anniversaries[0].calendar_type == "solar"


def test_photo_date_parses_chinese_formats():
    from backend.app.agent.tools import _photo_date, _photo_time

    assert _photo_date("2026年12月5日") == date(2026, 12, 5)
    assert _photo_date("2026/12/05") == date(2026, 12, 5)
    assert _photo_date("2026-12-05 19:30") == date(2026, 12, 5)
    assert _photo_date(None) is None
    assert _photo_time("19:30") == datetime(2026, 1, 1, 19, 30).time()
    assert _photo_time("2026-12-05T19:30") == datetime(2026, 1, 1, 19, 30).time()
