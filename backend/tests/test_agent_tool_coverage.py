"""Agent 工具与模块能力对齐测试

覆盖工具层容易与 router 脱节的几类问题：
- 列表结果缺少 id，导致 Agent 无法继续 update/delete
- router 支持但工具缺失的操作（工作日志编辑/删除、菜单删除）
- 快递物流轨迹、水电单价配置、记忆列表等只读能力
"""
import json
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.agent.context import (
    current_account_id,
    current_group_id,
    current_is_admin,
)
from backend.app.models.account import Account
from backend.app.models.anniversary import Anniversary
from backend.app.models.dish import Dish
from backend.app.models.dish_order import DishOrder, DishOrderItem
from backend.app.models.event import Event
from backend.app.models.group import UserGroup
from backend.app.models.memory import Memory
from backend.app.models.package import Package
from backend.app.models.rental import MeterReading
from backend.app.models.todo import Todo
from backend.app.models.work_log import WorkLog

TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


@pytest.fixture
async def tool_context(db_session: AsyncSession, monkeypatch):
    """把 Agent 工具切到测试库，并设置当前账户（管理员，便于测试配置类操作）"""
    import backend.app.agent.tools as agent_tools

    db_session.add(UserGroup(id=1, name="工具测试组"))
    db_session.add(
        Account(id=1, token="tool_token", nickname="工具人", role="admin", group_id=1)
    )
    await db_session.commit()

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    current_account_id.set("1")
    current_group_id.set(1)
    current_is_admin.set(True)
    yield
    current_account_id.set(None)
    current_group_id.set(None)
    current_is_admin.set(False)


@pytest.mark.asyncio
async def test_schedule_list_exposes_id_and_description(tool_context):
    """日程列表必须带 id，Agent 才能接着 update/delete"""
    from backend.app.agent.tools import schedule_tool

    result = await schedule_tool.ainvoke(
        {
            "action": "create",
            "title": "项目评审",
            "start_time": "2026-12-01 10:00",
            "description": "记得带需求文档",
        }
    )
    assert "已创建事件" in result

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "项目评审"))
        assert event is not None
        event_id = event.id

    result = await schedule_tool.ainvoke(
        {"action": "list", "start_date": "2026-12-01", "end_date": "2026-12-07"}
    )
    assert f"[{event_id}]" in result
    assert "项目评审" in result
    assert "记得带需求文档" in result


@pytest.mark.asyncio
async def test_todo_list_exposes_id_and_description(tool_context):
    """待办列表必须带 id，Agent 才能接着 complete/update/delete"""
    from backend.app.agent.tools import todo_tool

    result = await todo_tool.ainvoke(
        {"action": "add", "title": "交物业费", "description": "本月 20 号前"}
    )
    assert "已添加待办" in result

    async with AsyncSession(test_engine) as session:
        todo = await session.scalar(select(Todo).where(Todo.title == "交物业费"))
        assert todo is not None
        todo_id = todo.id

    result = await todo_tool.ainvoke({"action": "list"})
    assert f"[{todo_id}]" in result
    assert "交物业费" in result
    assert "本月 20 号前" in result


@pytest.mark.asyncio
async def test_work_log_tool_update_and_delete(tool_context):
    """工作日志支持编辑/删除单条内容和整条日志，与 router 对齐"""
    from backend.app.agent.tools import work_log_tool

    await work_log_tool.ainvoke({"action": "add", "content": "完成需求评审"})
    await work_log_tool.ainvoke({"action": "add", "content": "修复登录问题"})

    async with AsyncSession(test_engine) as session:
        log = await session.scalar(select(WorkLog))
        assert log is not None
        log_id = log.id

    listing = await work_log_tool.ainvoke({"action": "list"})
    assert f"[{log_id}]" in listing
    assert "#0" in listing and "#1" in listing

    result = await work_log_tool.ainvoke(
        {
            "action": "update",
            "log_id": log_id,
            "content_index": 0,
            "content": "完成需求评审（已修订）",
        }
    )
    assert "已更新" in result

    async with AsyncSession(test_engine) as session:
        log = await session.get(WorkLog, log_id)
        contents = json.loads(log.content)
        assert contents[0]["content"] == "完成需求评审（已修订）"
        assert contents[1]["content"] == "修复登录问题"

    result = await work_log_tool.ainvoke(
        {
            "action": "update",
            "log_id": log_id,
            "summary": "今天完成了两件事",
            "tags": "评审,修复",
        }
    )
    assert "已更新" in result

    async with AsyncSession(test_engine) as session:
        log = await session.get(WorkLog, log_id)
        assert log.summary == "今天完成了两件事"
        assert log.tags == "评审,修复"

    result = await work_log_tool.ainvoke(
        {"action": "delete", "log_id": log_id, "content_index": 1}
    )
    assert "已删除" in result

    async with AsyncSession(test_engine) as session:
        log = await session.get(WorkLog, log_id)
        assert len(json.loads(log.content)) == 1

    result = await work_log_tool.ainvoke({"action": "delete", "log_id": log_id})
    assert "已删除" in result

    async with AsyncSession(test_engine) as session:
        assert await session.get(WorkLog, log_id) is None


@pytest.mark.asyncio
async def test_menu_get_order_exposes_item_id_and_delete_order(tool_context):
    """菜单详情要给出菜品项 id，Agent 才能加菜后改菜/去菜；菜单也能删除"""
    from backend.app.agent.tools import menu_tool

    result = await menu_tool.ainvoke(
        {"action": "add_dish", "name": "番茄炒蛋", "category": "veg"}
    )
    assert "已把「番茄炒蛋」加入菜单库" in result

    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(select(Dish).where(Dish.name == "番茄炒蛋"))
        dish_id = dish.id

    result = await menu_tool.ainvoke(
        {
            "action": "create_order",
            "title": "晚餐菜单",
            "items": [{"dish_id": dish_id, "quantity": 2, "notes": "少油"}],
        }
    )
    assert "已生成菜单「晚餐菜单」" in result

    async with AsyncSession(test_engine) as session:
        order = await session.scalar(
            select(DishOrder).where(DishOrder.title == "晚餐菜单")
        )
        order_id = order.id
        item = await session.scalar(
            select(DishOrderItem).where(DishOrderItem.order_id == order_id)
        )
        item_id = item.id

    detail = await menu_tool.ainvoke({"action": "get_order", "order_id": order_id})
    assert f"[{item_id}]" in detail
    assert "番茄炒蛋" in detail

    result = await menu_tool.ainvoke({"action": "delete_order", "order_id": order_id})
    assert "已删除菜单" in result

    async with AsyncSession(test_engine) as session:
        assert await session.get(DishOrder, order_id) is None
        items = (await session.execute(select(DishOrderItem))).scalars().all()
        assert all(i.order_id != order_id for i in items)


@pytest.mark.asyncio
async def test_package_detail_returns_tracking_timeline(tool_context):
    """快递详情要能返回物流轨迹，而不只是最新状态"""
    from backend.app.agent.tools import package_tool

    async with AsyncSession(test_engine, expire_on_commit=False) as session:
        package = Package(
            tracking_number="SF1234567890",
            item_name="键盘",
            carrier_code="shunfeng",
            carrier_name="顺丰速运",
            status="运输中",
            last_update="2026-12-01 10:00 已到达杭州",
            tracking_info=json.dumps(
                [
                    {"time": "2026-12-01 10:00", "context": "已到达杭州转运中心"},
                    {"time": "2026-11-30 20:00", "context": "已从深圳发出"},
                ],
                ensure_ascii=False,
            ),
            created_by="1",
            group_id=1,
        )
        session.add(package)
        await session.commit()
        package_id = package.id

    result = await package_tool.ainvoke(
        {"action": "detail", "package_id": package_id}
    )
    assert "物流轨迹" in result
    assert "已到达杭州转运中心" in result
    assert "已从深圳发出" in result


@pytest.mark.asyncio
async def test_rental_list_exposes_id_and_config(tool_context):
    """抄表列表要带 id；水电单价可以被 Agent 查看/修改（管理员）"""
    from backend.app.agent.tools import rental_tool

    result = await rental_tool.ainvoke(
        {
            "action": "add_reading",
            "reading_date": "2026-12-01",
            "electricity_reading": 1200.5,
            "cold_water_reading": 88.2,
            "hot_water_reading": 33.1,
        }
    )
    assert "已记录" in result

    async with AsyncSession(test_engine) as session:
        reading = await session.scalar(select(MeterReading))
        reading_id = reading.id

    listing = await rental_tool.ainvoke(
        {
            "action": "list_readings",
            "start_date": "2026-12-01",
            "end_date": "2026-12-31",
        }
    )
    assert f"[{reading_id}]" in listing

    result = await rental_tool.ainvoke({"action": "get_config"})
    assert "电" in result and "水" in result

    from backend.app.config import get_settings

    settings = get_settings()
    original = settings.ELECTRICITY_PRICE
    try:
        result = await rental_tool.ainvoke(
            {"action": "update_config", "electricity_price": original + 0.01}
        )
        assert "已更新" in result
        assert abs(get_settings().ELECTRICITY_PRICE - (original + 0.01)) < 1e-9
    finally:
        get_settings().ELECTRICITY_PRICE = original


@pytest.mark.asyncio
async def test_anniversary_add_accepts_lunar_month_day(tool_context, monkeypatch):
    """Agent 可以直接传农历月日，由工具换算公历并给出农历倒计时"""
    import backend.app.agent.tools as agent_tools

    monkeypatch.setattr(agent_tools, "_today_shanghai", lambda: date(2026, 12, 5))

    result = await agent_tools.anniversary_tool.ainvoke(
        {
            "action": "add",
            "title": "奶奶农历生日",
            "calendar_type": "lunar",
            "lunar_month": 8,
            "lunar_day": 15,
            "repeat_rule": "yearly",
        }
    )
    assert "已添加纪念日" in result
    assert "农历八月十五" in result
    assert "下次 2027-09-15" in result
    assert "还有284天" in result

    async with AsyncSession(test_engine) as session:
        anniversary = await session.scalar(
            select(Anniversary).where(Anniversary.title == "奶奶农历生日")
        )
        assert anniversary is not None
        assert anniversary.calendar_type == "lunar"
        # 锚定 2026 农历年：八月十五 → 2026-09-25
        assert anniversary.date == date(2026, 9, 25)

    listing = await agent_tools.anniversary_tool.ainvoke({"action": "list"})
    assert "农历八月十五" in listing
    assert "下次 2027-09-15" in listing


@pytest.mark.asyncio
async def test_anniversary_add_lunar_leap_month(tool_context, monkeypatch):
    """闰月用负数传入；目标年份没有闰月时按同名平月计算"""
    import backend.app.agent.tools as agent_tools

    monkeypatch.setattr(agent_tools, "_today_shanghai", lambda: date(2026, 12, 5))

    result = await agent_tools.anniversary_tool.ainvoke(
        {
            "action": "add",
            "title": "闰六月初一",
            "calendar_type": "lunar",
            "lunar_year": 2025,
            "lunar_month": -6,
            "lunar_day": 1,
            "repeat_rule": "yearly",
        }
    )
    assert "已添加纪念日" in result
    assert "闰六月初一" in result
    assert "下次 2027-07-04" in result
    assert "该年无闰月" in result

    async with AsyncSession(test_engine) as session:
        anniversary = await session.scalar(
            select(Anniversary).where(Anniversary.title == "闰六月初一")
        )
        assert anniversary is not None
        assert anniversary.date == date(2025, 7, 25)


@pytest.mark.asyncio
async def test_anniversary_update_accepts_lunar_month_day(tool_context, monkeypatch):
    """编辑时也可以直接给农历月日，锚定年份取原日期的农历年"""
    import backend.app.agent.tools as agent_tools

    monkeypatch.setattr(agent_tools, "_today_shanghai", lambda: date(2026, 12, 5))

    await agent_tools.anniversary_tool.ainvoke(
        {
            "action": "add",
            "title": "改成农历",
            "date": "2020-10-01",
            "calendar_type": "solar",
            "repeat_rule": "yearly",
        }
    )
    async with AsyncSession(test_engine) as session:
        anniversary = await session.scalar(
            select(Anniversary).where(Anniversary.title == "改成农历")
        )
        anniversary_id = anniversary.id

    result = await agent_tools.anniversary_tool.ainvoke(
        {
            "action": "update",
            "anniversary_id": anniversary_id,
            "calendar_type": "lunar",
            "lunar_month": 9,
            "lunar_day": 1,
        }
    )
    assert "已更新纪念日" in result
    assert "农历九月初一" in result

    async with AsyncSession(test_engine) as session:
        anniversary = await session.get(Anniversary, anniversary_id)
        assert anniversary.calendar_type == "lunar"
        # 原日期 2020-10-01 的农历年是 2020（八月十五）
        assert anniversary.date == date(2020, 10, 17)


@pytest.mark.asyncio
async def test_memory_recall_without_query_lists_recent(tool_context):
    """recall 不带 query 时应列出最近记忆，对应 router 的列表能力"""
    from backend.app.agent.tools import memory_tool

    await memory_tool.ainvoke(
        {"action": "save", "content": "主人喜欢喝美式咖啡", "category": "habit"}
    )

    async with AsyncSession(test_engine) as session:
        memory = await session.scalar(select(Memory))
        memory_id = memory.id

    result = await memory_tool.ainvoke({"action": "recall"})
    assert f"[{memory_id}]" in result
    assert "美式咖啡" in result
