"""共享功能测试 - 验证组内共享和个人待办的可见性"""
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models.account import Account
from backend.app.models.group import UserGroup
from backend.app.models.todo import Todo

# 与 conftest 相同的测试数据库 URL（同一文件，表结构由 conftest 的 autouse fixture 管理）
TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


@pytest.fixture
async def setup_accounts(db_session: AsyncSession):
    """创建测试账户和用户组"""
    # 创建用户组
    group = UserGroup(id=1, name="测试组", description="测试用组")
    db_session.add(group)

    # 创建两个同组用户
    account1 = Account(id=1, token="token_user1", nickname="用户1", role="admin", group_id=1)
    account2 = Account(id=2, token="token_user2", nickname="用户2", role="user", group_id=1)
    # 创建一个无组用户
    account3 = Account(id=3, token="token_user3", nickname="用户3", role="user", group_id=None)

    db_session.add_all([account1, account2, account3])
    await db_session.commit()

    return {"group": group, "user1": account1, "user2": account2, "user3": account3}


@pytest.fixture
async def client_with_auth(db_session: AsyncSession):
    """获取带认证的测试客户端"""

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


# ==================== REST API 共享测试 ====================


@pytest.mark.asyncio
async def test_shared_todo_visible_to_group_member(client_with_auth: AsyncClient, setup_accounts):
    """测试：共享待办对同组成员可见"""
    client = client_with_auth

    # user1 创建一个共享待办
    resp = await client.post(
        "/api/todos/",
        json={"title": "买牛奶", "scope": "shared"},
        headers={"Authorization": "Bearer token_user1"},
    )
    assert resp.status_code == 200
    todo = resp.json()
    assert todo["scope"] == "shared"
    assert todo["title"] == "买牛奶"

    # user2 (同组) 应该能看到
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user2"},
    )
    assert resp.status_code == 200
    todos = resp.json()
    assert any(t["title"] == "买牛奶" for t in todos), \
        f"user2 应该能看到 user1 的共享待办，但列表为: {todos}"


@pytest.mark.asyncio
async def test_personal_todo_not_visible_to_other(client_with_auth: AsyncClient, setup_accounts):
    """测试：个人待办对同组其他成员不可见"""
    client = client_with_auth

    # user1 创建一个个人待办
    resp = await client.post(
        "/api/todos/",
        json={"title": "个人秘密", "scope": "personal"},
        headers={"Authorization": "Bearer token_user1"},
    )
    assert resp.status_code == 200
    assert resp.json()["scope"] == "personal"

    # user2 (同组) 不应该能看到
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user2"},
    )
    assert resp.status_code == 200
    todos = resp.json()
    assert not any(t["title"] == "个人秘密" for t in todos), \
        f"user2 不应该能看到 user1 的个人待办，但列表为: {todos}"


@pytest.mark.asyncio
async def test_personal_todo_visible_to_creator(client_with_auth: AsyncClient, setup_accounts):
    """测试：个人待办对创建者自己可见"""
    client = client_with_auth

    # user1 创建个人待办
    await client.post(
        "/api/todos/",
        json={"title": "我的个人待办", "scope": "personal"},
        headers={"Authorization": "Bearer token_user1"},
    )

    # user1 自己能看到
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user1"},
    )
    assert resp.status_code == 200
    todos = resp.json()
    assert any(t["title"] == "我的个人待办" for t in todos)


@pytest.mark.asyncio
async def test_user_without_group_only_sees_own_todos(client_with_auth: AsyncClient, setup_accounts):
    """测试：无组用户只能看到自己的待办"""
    client = client_with_auth

    # user1 创建共享待办
    await client.post(
        "/api/todos/",
        json={"title": "组内共享", "scope": "shared"},
        headers={"Authorization": "Bearer token_user1"},
    )

    # user3 (无组) 不应该能看到
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user3"},
    )
    assert resp.status_code == 200
    todos = resp.json()
    assert not any(t["title"] == "组内共享" for t in todos), \
        f"无组用户不应看到共享待办，但列表为: {todos}"


@pytest.mark.asyncio
async def test_update_scope_shared_to_personal(client_with_auth: AsyncClient, setup_accounts):
    """测试：通过 REST API 将共享待办改为个人"""
    client = client_with_auth

    # user1 创建共享待办
    resp = await client.post(
        "/api/todos/",
        json={"title": "待转换", "scope": "shared"},
        headers={"Authorization": "Bearer token_user1"},
    )
    todo_id = resp.json()["id"]

    # user2 能看到（共享中）
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user2"},
    )
    assert any(t["id"] == todo_id for t in resp.json())

    # user1 将其改为个人
    resp = await client.put(
        f"/api/todos/{todo_id}",
        json={"scope": "personal"},
        headers={"Authorization": "Bearer token_user1"},
    )
    assert resp.status_code == 200
    assert resp.json()["scope"] == "personal"

    # user2 现在不应该看到了
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user2"},
    )
    assert not any(t["id"] == todo_id for t in resp.json()), \
        "改为个人后，同组成员不应再看到该待办"


@pytest.mark.asyncio
async def test_update_scope_personal_to_shared(client_with_auth: AsyncClient, setup_accounts):
    """测试：通过 REST API 将个人待办改为共享"""
    client = client_with_auth

    # user1 创建个人待办
    resp = await client.post(
        "/api/todos/",
        json={"title": "待共享", "scope": "personal"},
        headers={"Authorization": "Bearer token_user1"},
    )
    todo_id = resp.json()["id"]

    # user2 看不到（个人中）
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user2"},
    )
    assert not any(t["id"] == todo_id for t in resp.json())

    # user1 将其改为共享
    resp = await client.put(
        f"/api/todos/{todo_id}",
        json={"scope": "shared"},
        headers={"Authorization": "Bearer token_user1"},
    )
    assert resp.status_code == 200
    assert resp.json()["scope"] == "shared"

    # user2 现在应该能看到了
    resp = await client.get(
        "/api/todos/",
        headers={"Authorization": "Bearer token_user2"},
    )
    assert any(t["id"] == todo_id for t in resp.json()), \
        "改为共享后，同组成员应该能看到该待办"


# ==================== Agent 工具代码验证 ====================


def test_agent_todo_tool_has_scope_parameter():
    """验证：Agent 工具 todo_tool 接受 scope 参数"""
    from backend.app.agent.tools import todo_tool

    # LangChain @tool wraps the function; check the tool's args schema
    schema = todo_tool.args_schema.model_json_schema()
    props = schema.get("properties", {})
    assert "scope" in props, f"todo_tool 工具缺少 scope 参数, 当前参数: {list(props.keys())}"


# 所有支持共享的领域分发器工具都应暴露 scope 和 shared_with 参数
AGENT_SHARING_TOOLS = [
    # 日程
    ("schedule_tool", ["scope", "shared_with"]),
    # 工作任务
    ("task_tool", ["scope", "shared_with"]),
    # 待办
    ("todo_tool", ["scope", "shared_with"]),
    # 快递
    ("package_tool", ["scope", "shared_with"]),
    # 纪念日
    ("anniversary_tool", ["scope", "shared_with"]),
    # 购物清单
    ("shopping_tool", ["scope", "shared_with"]),
    # 家庭小馆
    ("menu_tool", ["scope", "shared_with"]),
    # 愿望 / 礼物清单（默认不共享，可选指定共享）
    ("wish_tool", ["scope", "shared_with"]),
    # 租房水电
    ("rental_tool", ["scope", "shared_with"]),
]


@pytest.mark.parametrize("tool_name,required_params", AGENT_SHARING_TOOLS)
def test_agent_tools_expose_sharing_params(tool_name, required_params):
    """验证：所有支持共享模型的 Agent 工具都接受 scope/shared_with 参数"""
    import backend.app.agent.tools as agent_tools

    tool = getattr(agent_tools, tool_name)
    schema = tool.args_schema.model_json_schema()
    props = schema.get("properties", {})
    for param in required_params:
        assert param in props, f"{tool_name} 工具缺少 {param} 参数, 当前参数: {list(props.keys())}"


# ==================== Agent 工具共享行为测试 ====================


@pytest.fixture
def agent_tool_context(monkeypatch):
    """将 Agent 工具的数据库会话替换为测试引擎，并提供账户上下文切换"""
    import backend.app.agent.tools as agent_tools
    from backend.app.agent.context import current_account_id, current_group_id

    def test_session_factory():
        # 与生产环境 async_session_factory 保持一致（expire_on_commit=False）
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)

    class ContextSwitcher:
        """切换 agent 工具当前的账户/组上下文，退出时恢复"""

        def set(self, account_id: str, group_id):
            current_account_id.set(account_id)
            current_group_id.set(group_id)

        def reset(self):
            # 注意：测试跑在独立 asyncio context 中，teardown 时无法 reset(token)，直接置 None
            current_account_id.set(None)
            current_group_id.set(None)

    switcher = ContextSwitcher()
    yield switcher
    switcher.reset()


@pytest.mark.asyncio
async def test_agent_create_event_shared_by_default(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(create) 默认组内共享"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)

    result = await schedule_tool.ainvoke(
        {"action": "create", "title": "组内共享事件", "start_time": "2026-08-20 10:00"}
    )
    assert "已创建事件" in result

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "组内共享事件"))
        assert event is not None
        assert event.scope == "shared"
        assert event.group_id == 1
        assert event.shared_with is None


@pytest.mark.asyncio
async def test_agent_create_event_personal(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(create) 支持 personal 范围"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)

    result = await schedule_tool.ainvoke(
        {"action": "create", "title": "个人事件", "start_time": "2026-08-20 10:00", "scope": "personal"}
    )
    assert "已创建事件" in result

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "个人事件"))
        assert event.scope == "personal"
        assert event.group_id is None


@pytest.mark.asyncio
async def test_agent_create_event_shared_with_by_id(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(create) 支持指定成员共享（按ID）"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)

    result = await schedule_tool.ainvoke(
        {"action": "create", "title": "指定共享事件", "start_time": "2026-08-20 10:00", "shared_with": "2"}
    )
    assert "已创建事件" in result

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "指定共享事件"))
        assert event.scope == "shared"
        assert event.shared_with == '["2"]'
        assert event.group_id is None  # 指定成员共享时不走组内共享


@pytest.mark.asyncio
async def test_agent_create_event_shared_with_by_nickname(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(create) 支持指定成员共享（按昵称）"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)

    result = await schedule_tool.ainvoke(
        {"action": "create", "title": "昵称共享事件", "start_time": "2026-08-20 10:00", "shared_with": "用户2"}
    )
    assert "已创建事件" in result

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "昵称共享事件"))
        assert event.shared_with == '["2"]'


@pytest.mark.asyncio
async def test_agent_list_events_shows_group_shared(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(list) 能看到组内共享事件"""
    from backend.app.agent.tools import schedule_tool

    # user1 创建组内共享事件
    agent_tool_context.set("1", 1)
    await schedule_tool.ainvoke(
        {"action": "create", "title": "明天开会", "start_time": "2026-08-20 10:00"}
    )

    # user2（同组）通过 list 应能看到
    agent_tool_context.set("2", 1)
    result = await schedule_tool.ainvoke(
        {"action": "list", "start_date": "2026-08-20", "end_date": "2026-08-20"}
    )
    assert "明天开会" in result, f"user2 应能看到组内共享事件，但结果为: {result}"


@pytest.mark.asyncio
async def test_agent_list_events_hides_personal(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(list) 看不到别人的个人事件"""
    from backend.app.agent.tools import schedule_tool

    # user1 创建个人事件
    agent_tool_context.set("1", 1)
    await schedule_tool.ainvoke(
        {"action": "create", "title": "私密日程", "start_time": "2026-08-20 10:00", "scope": "personal"}
    )

    # user2（同组）不应看到
    agent_tool_context.set("2", 1)
    result = await schedule_tool.ainvoke(
        {"action": "list", "start_date": "2026-08-20", "end_date": "2026-08-20"}
    )
    assert "私密日程" not in result, f"user2 不应看到别人的个人事件，但结果为: {result}"


@pytest.mark.asyncio
async def test_agent_update_event_changes_scope(setup_accounts, agent_tool_context):
    """验证：Agent 工具 schedule_tool(update) 可修改事件的共享范围"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)
    await schedule_tool.ainvoke(
        {"action": "create", "title": "待转换事件", "start_time": "2026-08-20 10:00"}
    )

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "待转换事件"))
        event_id = event.id

    # 改为个人
    result = await schedule_tool.ainvoke({"action": "update", "event_id": event_id, "scope": "personal"})
    assert "已更新" in result

    async with AsyncSession(test_engine) as session:
        event = await session.get(Event, event_id)
        assert event.scope == "personal"
        assert event.group_id is None


# ==================== 购物清单 Agent 工具回归测试 ====================


@pytest.mark.asyncio
async def test_agent_shopping_add_list_update(setup_accounts, agent_tool_context):
    """回归：shopping_tool 的 add/list/update 不能传模型上已不存在的字段

    历史 bug：ShoppingItem 删掉 quantity 字段后，工具仍往构造函数传 quantity，
    导致任何一次「添加到购物清单」都抛 TypeError。
    """
    from backend.app.agent.tools import shopping_tool
    from backend.app.models.shopping import ShoppingItem

    agent_tool_context.set("1", 1)

    result = await shopping_tool.ainvoke(
        {"action": "add", "name": "番茄", "notes": "3个"}
    )
    assert "已添加购物清单" in result

    async with AsyncSession(test_engine) as session:
        item = await session.scalar(select(ShoppingItem).where(ShoppingItem.name == "番茄"))
        assert item is not None
        assert item.notes == "3个"
        item_id = item.id

    listed = await shopping_tool.ainvoke({"action": "list"})
    assert "番茄" in listed
    assert "3个" in listed

    updated = await shopping_tool.ainvoke(
        {"action": "update", "item_id": item_id, "notes": "5个"}
    )
    assert "已更新" in updated

    async with AsyncSession(test_engine) as session:
        item = await session.get(ShoppingItem, item_id)
        assert item.notes == "5个"


# ==================== Agent 工具健壮性（参数校验 / 日期解析） ====================


@pytest.mark.asyncio
async def test_agent_rejects_invalid_scope(setup_accounts, agent_tool_context):
    """无效可见范围应返回中文错误，而不是写入脏数据"""
    from backend.app.agent.tools import todo_tool

    agent_tool_context.set("1", 1)
    result = await todo_tool.ainvoke(
        {"action": "add", "title": "无效范围", "scope": "private"}
    )
    assert "❌" in result
    assert "可见范围" in result


@pytest.mark.asyncio
async def test_agent_rejects_invalid_datetime(setup_accounts, agent_tool_context):
    """自然语言/错误格式的日期应返回友好提示，不让工具抛异常"""
    from backend.app.agent.tools import schedule_tool

    agent_tool_context.set("1", 1)
    result = await schedule_tool.ainvoke(
        {"action": "create", "title": "格式错误", "start_time": "明天上午"}
    )
    assert "❌" in result
    assert "开始时间" in result


@pytest.mark.asyncio
async def test_agent_rejects_unknown_shared_nickname(
    setup_accounts, agent_tool_context
):
    """昵称找不到时应报错，不能悄悄退化成组内共享"""
    from backend.app.agent.tools import todo_tool
    from backend.app.models.todo import Todo

    agent_tool_context.set("1", 1)
    result = await todo_tool.ainvoke(
        {"action": "add", "title": "找不到人", "shared_with": "不存在的人"}
    )
    assert "未找到共享成员" in result

    async with AsyncSession(test_engine) as session:
        todo = await session.scalar(
            select(Todo).where(Todo.title == "找不到人")
        )
        assert todo is None


@pytest.mark.asyncio
async def test_agent_targeted_share_to_personal_clears_shared_with(
    setup_accounts, agent_tool_context
):
    """指定共享改为个人时，必须清空 shared_with（否则旧成员仍可见）"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)
    await schedule_tool.ainvoke(
        {
            "action": "create",
            "title": "指定共享事件",
            "start_time": "2026-08-20 10:00",
            "shared_with": "2",
        }
    )

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(
            select(Event).where(Event.title == "指定共享事件")
        )
        assert event.shared_with == '["2"]'
        event_id = event.id

    result = await schedule_tool.ainvoke(
        {"action": "update", "event_id": event_id, "scope": "personal"}
    )
    assert "已更新" in result

    async with AsyncSession(test_engine) as session:
        event = await session.get(Event, event_id)
        assert event.scope == "personal"
        assert event.shared_with is None
        assert event.group_id is None

    # 之前被指定共享的成员不应再看到
    agent_tool_context.set("2", 1)
    listed = await schedule_tool.ainvoke(
        {"action": "list", "start_date": "2026-08-20", "end_date": "2026-08-20"}
    )
    assert "指定共享事件" not in listed


@pytest.mark.asyncio
async def test_agent_schedule_all_day(setup_accounts, agent_tool_context):
    """日程工具支持全天事件，并在列表里标记为全天"""
    from backend.app.agent.tools import schedule_tool
    from backend.app.models.event import Event

    agent_tool_context.set("1", 1)
    result = await schedule_tool.ainvoke(
        {
            "action": "create",
            "title": "团建",
            "start_time": "2026-08-20 09:00",
            "all_day": True,
        }
    )
    assert "已创建事件" in result

    async with AsyncSession(test_engine) as session:
        event = await session.scalar(select(Event).where(Event.title == "团建"))
        assert event.all_day is True

    listed = await schedule_tool.ainvoke(
        {"action": "list", "start_date": "2026-08-20", "end_date": "2026-08-20"}
    )
    assert "全天 - 团建" in listed


# ==================== Agent 工具字段/能力补齐 ====================


@pytest.mark.asyncio
async def test_agent_package_update_phone(
    setup_accounts, agent_tool_context, monkeypatch
):
    """快递工具 update 应真正写入 phone（此前参数被忽略）"""
    import backend.app.agent.tools as agent_tools
    from backend.app.models.package import Package

    async def fake_detect(tracking_number):
        return "shunfeng", "顺丰速运"

    async def fake_refresh(carrier_code, tracking_number, phone):
        return {"status": "运输中", "last_update": "已揽收", "tracking_info": []}

    monkeypatch.setattr(agent_tools, "detect_carrier", fake_detect)
    monkeypatch.setattr(agent_tools, "refresh_package_status", fake_refresh)

    agent_tool_context.set("1", 1)
    result = await agent_tools.package_tool.ainvoke(
        {"action": "add", "tracking_number": "SF123456", "item_name": "耳机"}
    )
    assert "已添加快递" in result

    async with AsyncSession(test_engine) as session:
        package = await session.scalar(
            select(Package).where(Package.tracking_number == "SF123456")
        )
        package_id = package.id

    result = await agent_tools.package_tool.ainvoke(
        {"action": "update", "package_id": package_id, "phone": "13800000000"}
    )
    assert "手机号" in result

    async with AsyncSession(test_engine) as session:
        package = await session.get(Package, package_id)
        assert package.phone == "13800000000"


@pytest.mark.asyncio
async def test_agent_rental_update_duplicate_date(
    setup_accounts, agent_tool_context
):
    """抄表日期改成已存在的日期时，返回可读提示而不是 IntegrityError"""
    from datetime import date

    from backend.app.agent.tools import rental_tool
    from backend.app.models.rental import MeterReading

    agent_tool_context.set("1", 1)
    for reading_date in ("2026-08-20", "2026-08-21"):
        result = await rental_tool.ainvoke(
            {
                "action": "add_reading",
                "reading_date": reading_date,
                "electricity_reading": 100,
                "cold_water_reading": 10,
                "hot_water_reading": 5,
            }
        )
        assert "已记录" in result

    async with AsyncSession(test_engine) as session:
        reading = await session.scalar(
            select(MeterReading).where(MeterReading.reading_date == date(2026, 8, 21))
        )
        reading_id = reading.id

    result = await rental_tool.ainvoke(
        {
            "action": "update_reading",
            "reading_id": reading_id,
            "reading_date": "2026-08-20",
        }
    )
    assert "已有抄表记录" in result


@pytest.mark.asyncio
async def test_agent_anniversary_lunar_and_monthly(
    setup_accounts, agent_tool_context
):
    """纪念日工具支持日历类型和每月重复"""
    from backend.app.agent.tools import anniversary_tool
    from backend.app.models.anniversary import Anniversary

    agent_tool_context.set("1", 1)
    result = await anniversary_tool.ainvoke(
        {
            "action": "add",
            "title": "农历纪念日",
            "date": "2026-09-25",
            "calendar_type": "lunar",
            "repeat_rule": "monthly",
        }
    )
    assert "已添加纪念日" in result

    async with AsyncSession(test_engine) as session:
        anniversary = await session.scalar(
            select(Anniversary).where(Anniversary.title == "农历纪念日")
        )
        assert anniversary.calendar_type == "lunar"
        assert anniversary.repeat_rule == "monthly"

    listed = await anniversary_tool.ainvoke({"action": "list"})
    assert "农历纪念日" in listed
    assert "农历" in listed
    assert "每月" in listed


@pytest.mark.asyncio
async def test_agent_memory_update(setup_accounts, agent_tool_context):
    """长期记忆支持修改（与 REST API 对齐）"""
    from backend.app.agent.tools import memory_tool
    from backend.app.models.memory import Memory

    agent_tool_context.set("1", 1)
    await memory_tool.ainvoke(
        {"action": "save", "content": "喜欢咖啡", "category": "habit"}
    )

    async with AsyncSession(test_engine) as session:
        memory = await session.scalar(
            select(Memory).where(Memory.content == "喜欢咖啡")
        )
        memory_id = memory.id

    result = await memory_tool.ainvoke(
        {"action": "update", "memory_id": memory_id, "content": "喜欢美式咖啡"}
    )
    assert "已更新记忆" in result

    async with AsyncSession(test_engine) as session:
        memory = await session.get(Memory, memory_id)
        assert memory.content == "喜欢美式咖啡"


@pytest.mark.asyncio
async def test_agent_menu_dish_rejects_personal_scope(
    setup_accounts, agent_tool_context
):
    """菜品只按家庭组共享，Agent 不应悄悄忽略个人/指定共享请求"""
    from backend.app.agent.tools import menu_tool
    from backend.app.models.dish import Dish

    agent_tool_context.set("1", 1)
    result = await menu_tool.ainvoke(
        {"action": "add_dish", "name": "私房菜", "scope": "personal"}
    )
    assert "❌" in result
    assert "家庭组" in result

    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(select(Dish).where(Dish.name == "私房菜"))
        assert dish is None


@pytest.mark.asyncio
async def test_agent_personal_item_shared_by_shared_with_only(
    setup_accounts, agent_tool_context
):
    """个人待办只传 shared_with 时，应自动切换为指定共享"""
    from backend.app.agent.tools import todo_tool
    from backend.app.models.todo import Todo

    agent_tool_context.set("1", 1)
    await todo_tool.ainvoke(
        {"action": "add", "title": "先私有后共享", "scope": "personal"}
    )

    async with AsyncSession(test_engine) as session:
        todo = await session.scalar(
            select(Todo).where(Todo.title == "先私有后共享")
        )
        todo_id = todo.id

    result = await todo_tool.ainvoke(
        {"action": "update", "todo_id": todo_id, "shared_with": "2"}
    )
    assert "已更新" in result

    async with AsyncSession(test_engine) as session:
        todo = await session.get(Todo, todo_id)
        assert todo.scope == "shared"
        assert todo.shared_with == '["2"]'
        assert todo.group_id is None


# ==================== 日程 / 任务 REST 共享（AI 工具能力落地） ====================


@pytest.mark.asyncio
async def test_events_rest_sharing_visibility_and_permissions(
    client_with_auth: AsyncClient, setup_accounts
):
    """日程 REST API 支持共享：工具设置的共享范围在界面同样可见"""
    client = client_with_auth
    user1 = {"Authorization": "Bearer token_user1"}
    user2 = {"Authorization": "Bearer token_user2"}
    user3 = {"Authorization": "Bearer token_user3"}

    # 默认创建即组内共享
    resp = await client.post(
        "/api/events/",
        json={"title": "家庭聚餐", "start_time": "2026-08-20 10:00"},
        headers=user1,
    )
    assert resp.status_code == 200, resp.text
    event = resp.json()
    assert event["scope"] == "shared"
    assert event["shared_with"] == []
    assert event["group_id"] == 1
    assert event["created_by"] == "1"
    event_id = event["id"]

    # 同组成员可见，可查看详情，但不能修改别人的日程
    resp = await client.get("/api/events/", headers=user2)
    assert any(item["id"] == event_id for item in resp.json())
    assert (await client.get(f"/api/events/{event_id}", headers=user2)).status_code == 200
    assert (
        await client.put(
            f"/api/events/{event_id}", json={"title": "抢改"}, headers=user2
        )
    ).status_code == 403

    # 未分组用户不可见
    resp = await client.get("/api/events/", headers=user3)
    assert all(item["id"] != event_id for item in resp.json())

    # 个人日程对同组不可见
    resp = await client.post(
        "/api/events/",
        json={
            "title": "私人日程",
            "start_time": "2026-08-20 10:00",
            "scope": "personal",
        },
        headers=user1,
    )
    personal_id = resp.json()["id"]
    resp = await client.get("/api/events/", headers=user2)
    assert all(item["id"] != personal_id for item in resp.json())

    # 指定共享只对目标成员可见
    resp = await client.post(
        "/api/events/",
        json={
            "title": "只给用户2",
            "start_time": "2026-08-20 10:00",
            "shared_with": ["2"],
        },
        headers=user1,
    )
    targeted = resp.json()
    assert targeted["shared_with"] == ["2"]
    assert targeted["group_id"] is None
    resp = await client.get("/api/events/", headers=user2)
    assert any(item["id"] == targeted["id"] for item in resp.json())
    resp = await client.get("/api/events/", headers=user3)
    assert all(item["id"] != targeted["id"] for item in resp.json())


@pytest.mark.asyncio
async def test_tasks_rest_sharing_and_agent_tool_consistency(
    client_with_auth: AsyncClient, setup_accounts, agent_tool_context
):
    """任务 REST API 支持共享，且 Agent 工具能看到界面创建的任务"""
    client = client_with_auth
    user1 = {"Authorization": "Bearer token_user1"}
    user2 = {"Authorization": "Bearer token_user2"}

    resp = await client.post(
        "/api/tasks/",
        json={"content": "一起整理房间"},
        headers=user1,
    )
    assert resp.status_code == 200, resp.text
    task = resp.json()
    assert task["scope"] == "shared"
    assert task["shared_with"] == []
    assert task["group_id"] == 1
    assert task["created_by"] == "1"
    task_id = task["id"]

    # 同组成员可见、可读，但不能修改
    resp = await client.get("/api/tasks/", headers=user2)
    assert any(item["id"] == task_id for item in resp.json())
    assert (await client.get(f"/api/tasks/{task_id}", headers=user2)).status_code == 200
    assert (
        await client.put(
            f"/api/tasks/{task_id}", json={"progress": 50}, headers=user2
        )
    ).status_code == 403

    # Agent 工具也能看到这条共享任务
    from backend.app.agent.tools import task_tool

    agent_tool_context.set("2", 1)
    listed = await task_tool.ainvoke({"action": "list"})
    assert "一起整理房间" in listed

    # 个人任务对同组不可见
    resp = await client.post(
        "/api/tasks/",
        json={"content": "私人任务", "scope": "personal"},
        headers=user1,
    )
    personal_id = resp.json()["id"]
    resp = await client.get("/api/tasks/", headers=user2)
    assert all(item["id"] != personal_id for item in resp.json())


@pytest.mark.asyncio
async def test_events_rest_scope_switch_clears_shared_with(
    client_with_auth: AsyncClient, setup_accounts
):
    """日程从指定共享改为个人时，必须清空 shared_with"""
    client = client_with_auth
    user1 = {"Authorization": "Bearer token_user1"}
    user2 = {"Authorization": "Bearer token_user2"}

    resp = await client.post(
        "/api/events/",
        json={
            "title": "先指定后个人",
            "start_time": "2026-08-20 10:00",
            "shared_with": ["2"],
        },
        headers=user1,
    )
    event_id = resp.json()["id"]
    assert resp.json()["shared_with"] == ["2"]

    resp = await client.put(
        f"/api/events/{event_id}",
        json={"scope": "personal"},
        headers=user1,
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()
    assert updated["scope"] == "personal"
    assert updated["shared_with"] == []
    assert updated["group_id"] is None

    resp = await client.get("/api/events/", headers=user2)
    assert all(item["id"] != event_id for item in resp.json())


@pytest.mark.asyncio
async def test_tasks_rest_scope_switch_clears_shared_with(
    client_with_auth: AsyncClient, setup_accounts
):
    """任务从指定共享改为个人时，必须清空 shared_with"""
    client = client_with_auth
    user1 = {"Authorization": "Bearer token_user1"}
    user2 = {"Authorization": "Bearer token_user2"}

    resp = await client.post(
        "/api/tasks/",
        json={"content": "先指定后个人", "shared_with": ["2"]},
        headers=user1,
    )
    task_id = resp.json()["id"]
    assert resp.json()["shared_with"] == ["2"]

    resp = await client.put(
        f"/api/tasks/{task_id}",
        json={"scope": "personal"},
        headers=user1,
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()
    assert updated["scope"] == "personal"
    assert updated["shared_with"] == []
    assert updated["group_id"] is None

    resp = await client.get("/api/tasks/", headers=user2)
    assert all(item["id"] != task_id for item in resp.json())



@pytest.mark.asyncio
@pytest.mark.parametrize(
    "endpoint,create_payload,list_endpoint",
    [
        ("/api/todos/", {"title": "指定共享待办"}, "/api/todos/"),
        (
            "/api/anniversaries/",
            {"title": "指定共享纪念日", "date": "2026-08-20"},
            "/api/anniversaries/",
        ),
        ("/api/shopping/", {"name": "指定共享牛奶"}, "/api/shopping/"),
    ],
)
async def test_rest_scope_switch_to_personal_clears_shared_with(
    client_with_auth: AsyncClient,
    setup_accounts,
    endpoint: str,
    create_payload: dict,
    list_endpoint: str,
):
    """指定共享 -> personal 时必须清空 shared_with，原共享成员不可见"""
    client = client_with_auth
    user1 = {"Authorization": "Bearer token_user1"}
    user2 = {"Authorization": "Bearer token_user2"}

    resp = await client.post(
        endpoint, json={**create_payload, "shared_with": ["2"]}, headers=user1
    )
    assert resp.status_code == 200, resp.text
    item = resp.json()
    assert item["shared_with"] == ["2"]

    resp = await client.put(
        f"{endpoint}{item['id']}", json={"scope": "personal"}, headers=user1
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()
    assert updated["scope"] == "personal"
    assert updated["shared_with"] == []
    assert updated.get("group_id") is None

    resp = await client.get(list_endpoint, headers=user2)
    assert response_ok(resp)
    assert all(entry["id"] != item["id"] for entry in resp.json())


def response_ok(response) -> bool:
    """列表接口成功即可（不同 domain 返回字段不同）"""
    assert response.status_code == 200, response.text
    return True
