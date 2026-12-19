"""家庭小馆测试 — 菜单库、点单生成菜单、购物清单与 Agent 工具"""
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.models.account import Account
from backend.app.models.dish import Dish
from backend.app.models.dish_order import DishOrder
from backend.app.models.group import UserGroup
from backend.app.models.shopping import ShoppingItem

# 与 conftest 使用同一个测试数据库文件
TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"
test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def menu_accounts(db_session: AsyncSession):
    """点菜测试账户：同组管理员/成员、无组用户、外组管理员、其他家庭"""
    db_session.add(UserGroup(id=1, name="点菜测试组"))
    db_session.add(UserGroup(id=2, name="另一个家庭"))
    db_session.add_all(
        [
            Account(id=1, token="menu_admin", nickname="大厨", role="admin", group_id=1),
            Account(id=2, token="menu_user", nickname="吃货", role="user", group_id=1),
            Account(id=3, token="menu_outsider", nickname="路人", role="user", group_id=None),
            Account(id=4, token="menu_other_admin", nickname="外组管理员", role="admin", group_id=None),
            Account(id=5, token="menu_other_family", nickname="别家人", role="user", group_id=2),
            Account(id=6, token="menu_family", nickname="家人", role="user", group_id=1),
        ]
    )
    await db_session.commit()
    return {"group_id": 1}


async def create_dish(
    client: AsyncClient,
    token: str = "menu_admin",
    **overrides,
) -> dict:
    payload = {
        "name": "番茄炒蛋",
        "category": "veg",
        "description": "酸甜下饭",
        "image_url": "/files/menu/test.jpg",
        "ingredients": [
            {"name": "番茄", "amount": "3个"},
            {"name": "鸡蛋", "amount": "4个"},
        ],
        "tags": ["下饭", "快手"],
    }
    payload.update(overrides)
    response = await client.post(
        "/api/menu/dishes", json=payload, headers=auth(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_order(
    client: AsyncClient,
    token: str,
    items: list[dict],
    **overrides,
) -> dict:
    payload = {"items": items}
    payload.update(overrides)
    response = await client.post(
        "/api/menu/orders", json=payload, headers=auth(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


# ==================== 菜单库 ====================


@pytest.mark.asyncio
async def test_dish_create_binds_to_group(
    client: AsyncClient, menu_accounts
):
    """任何人上传的菜品都只归属家庭组：同组可见，外组/无组不可见"""
    dish = await create_dish(client, token="menu_user", name="吃货的红烧肉")

    assert dish["group_id"] == 1
    assert dish["created_by"] == "2"
    assert "scope" not in dish
    assert "shared_with" not in dish
    assert dish["available"] is True
    assert dish["ingredients"] == [
        {"name": "番茄", "amount": "3个"},
        {"name": "鸡蛋", "amount": "4个"},
    ]
    assert dish["tags"] == ["下饭", "快手"]

    for token in ("menu_admin", "menu_user", "menu_family"):
        response = await client.get("/api/menu/dishes", headers=auth(token))
        assert any(item["id"] == dish["id"] for item in response.json())

    for token in ("menu_other_family", "menu_outsider"):
        response = await client.get("/api/menu/dishes", headers=auth(token))
        assert all(item["id"] != dish["id"] for item in response.json())


@pytest.mark.asyncio
async def test_dish_ignores_legacy_scope_fields(
    client: AsyncClient, menu_accounts
):
    """旧版前端仍可能传 scope/shared_with，后端一律按家庭组共享处理"""
    dish = await create_dish(
        client, name="旧版前端的菜", scope="personal", shared_with=["3"]
    )

    assert dish["group_id"] == 1
    assert "scope" not in dish
    assert "shared_with" not in dish

    response = await client.get(
        f"/api/menu/dishes/{dish['id']}", headers=auth("menu_family")
    )
    assert response.status_code == 200

    response = await client.post(
        "/api/menu/orders",
        json={"items": [{"dish_id": dish["id"], "quantity": 1}]},
        headers=auth("menu_other_family"),
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_any_group_member_can_modify_any_dish(
    client: AsyncClient, menu_accounts
):
    """菜品不绑定用户：同组任何成员都能修改、清空字段和删除别人上传的菜"""
    dish = await create_dish(client, token="menu_user")

    # 非创建者、非管理员，但同组 → 可以修改
    response = await client.put(
        f"/api/menu/dishes/{dish['id']}",
        json={
            "name": "番茄炒蛋（家人改）",
            "category": "meat",
            "description": None,
            "image_url": None,
            "ingredients": [],
            "tags": [],
            "available": False,
        },
        headers=auth("menu_family"),
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["name"] == "番茄炒蛋（家人改）"
    assert updated["category"] == "meat"
    assert updated["description"] is None
    assert updated["image_url"] is None
    assert updated["ingredients"] == []
    assert updated["tags"] == []
    assert updated["available"] is False
    # 上传者只是记录，不会因为被修改而变化
    assert updated["created_by"] == "2"

    available = await client.get(
        "/api/menu/dishes?available=true", headers=auth("menu_admin")
    )
    assert all(item["id"] != dish["id"] for item in available.json())

    unavailable = await client.get(
        "/api/menu/dishes?available=false", headers=auth("menu_admin")
    )
    assert any(item["id"] == dish["id"] for item in unavailable.json())

    # 外组家庭不能修改或删除
    response = await client.put(
        f"/api/menu/dishes/{dish['id']}",
        json={"name": "别家人改的"},
        headers=auth("menu_other_family"),
    )
    assert response.status_code == 403
    response = await client.delete(
        f"/api/menu/dishes/{dish['id']}", headers=auth("menu_other_family")
    )
    assert response.status_code == 403

    # 同组另一位成员（仍然不是创建者）可以删除
    response = await client.delete(
        f"/api/menu/dishes/{dish['id']}", headers=auth("menu_family")
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_dish_group_stays_when_edited_by_other_member(
    client: AsyncClient, menu_accounts
):
    """同组成员修改别人的菜时，菜品仍归属原家庭组，上传者记录不变"""
    dish = await create_dish(client, token="menu_user", name="吃货的菜")
    assert dish["group_id"] == 1

    response = await client.put(
        f"/api/menu/dishes/{dish['id']}",
        json={"name": "家人改过的菜"},
        headers=auth("menu_family"),
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["group_id"] == 1
    assert updated["created_by"] == "2"


@pytest.mark.asyncio
async def test_ungrouped_user_cannot_upload_dish(
    client: AsyncClient, menu_accounts
):
    """菜品必须归属家庭组：未分组用户上传会被拒绝，菜单库也为空"""
    response = await client.post(
        "/api/menu/dishes", json={"name": "野生菜"}, headers=auth("menu_outsider")
    )
    assert response.status_code == 400
    assert "家庭组" in response.json()["detail"]

    response = await client.get("/api/menu/dishes", headers=auth("menu_outsider"))
    assert response.status_code == 200
    assert response.json() == []


# ==================== 点单生成菜单 ====================


@pytest.mark.asyncio
async def test_order_snapshot_and_custom_dish(
    client: AsyncClient, menu_accounts
):
    """点菜生成菜单时保存快照；菜单库删除菜品不影响历史菜单"""
    dish = await create_dish(client)

    order = await create_order(
        client,
        "menu_admin",
        [{"dish_id": dish["id"], "quantity": 2}],
        title="今晚菜单",
        notes="少辣",
    )
    assert order["title"] == "今晚菜单"
    assert order["notes"] == "少辣"
    assert order["scope"] == "shared"
    assert order["group_id"] == 1
    assert order["dish_count"] == 1
    assert order["item_count"] == 2

    item = order["items"][0]
    assert item["dish_name"] == "番茄炒蛋"
    assert item["image_url"] == "/files/menu/test.jpg"
    assert item["quantity"] == 2
    assert item["ingredients"][0] == {"name": "番茄", "amount": "3个"}

    # 菜单库里没有的菜可以直接写菜名
    custom = await create_order(
        client,
        "menu_admin",
        [{"dish_name": "外卖烤鸭", "quantity": 1}],
        title="加点硬菜",
    )
    custom_item = custom["items"][0]
    assert custom_item["dish_id"] is None
    assert custom_item["dish_name"] == "外卖烤鸭"
    assert custom_item["category"] == "other"

    # 删除菜单库里的菜后，已生成的菜单仍保留快照
    response = await client.delete(
        f"/api/menu/dishes/{dish['id']}", headers=auth("menu_admin")
    )
    assert response.status_code == 200

    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_admin")
    )
    assert response.status_code == 200
    snapshot = response.json()["items"][0]
    assert snapshot["dish_name"] == "番茄炒蛋"
    assert snapshot["image_url"] == "/files/menu/test.jpg"
    assert len(snapshot["ingredients"]) == 2
    # 快照行不再指向已删除的菜品，避免悬空引用
    assert snapshot["dish_id"] is None


@pytest.mark.asyncio
async def test_order_append_merges_same_dish(
    client: AsyncClient, menu_accounts
):
    """继续加菜：同菜同备注合并数量，不同备注单独成行"""
    dish = await create_dish(client)
    order = await create_order(
        client, "menu_admin", [{"dish_id": dish["id"], "quantity": 1}]
    )

    response = await client.post(
        f"/api/menu/orders/{order['id']}/items",
        json={"items": [{"dish_id": dish["id"], "quantity": 2}]},
        headers=auth("menu_user"),
    )
    assert response.status_code == 200, response.text
    merged = response.json()
    assert merged["dish_count"] == 1
    assert merged["item_count"] == 3
    assert merged["items"][0]["quantity"] == 3

    response = await client.post(
        f"/api/menu/orders/{order['id']}/items",
        json={
            "items": [
                {"dish_id": dish["id"], "quantity": 1, "notes": "少辣"}
            ]
        },
        headers=auth("menu_user"),
    )
    assert response.status_code == 200, response.text
    with_note = response.json()
    assert with_note["dish_count"] == 2
    assert with_note["item_count"] == 4
    assert any(item["notes"] == "少辣" for item in with_note["items"])


@pytest.mark.asyncio
async def test_order_permissions(client: AsyncClient, menu_accounts):
    """菜单编辑仅创建者/管理员；共享成员可加菜和自己点的菜"""
    dish = await create_dish(client)
    order = await create_order(
        client, "menu_admin", [{"dish_id": dish["id"], "quantity": 1}]
    )
    first_item_id = order["items"][0]["id"]

    # 同组可见，无组用户不可见
    user2_list = await client.get(
        "/api/menu/orders", headers=auth("menu_user")
    )
    assert any(item["id"] == order["id"] for item in user2_list.json())

    outsider_get = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_outsider")
    )
    assert outsider_get.status_code == 403

    # 非创建者不能改菜单本身
    response = await client.put(
        f"/api/menu/orders/{order['id']}",
        json={"title": "抢个标题"},
        headers=auth("menu_user"),
    )
    assert response.status_code == 403
    response = await client.delete(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_user")
    )
    assert response.status_code == 403

    # 共享成员可以往开放菜单里加菜（带自己的口味备注）
    response = await client.post(
        f"/api/menu/orders/{order['id']}/items",
        json={
            "items": [
                {"dish_id": dish["id"], "quantity": 1, "notes": "加辣"}
            ]
        },
        headers=auth("menu_user"),
    )
    assert response.status_code == 200, response.text
    added = next(
        item for item in response.json()["items"] if item["notes"] == "加辣"
    )
    assert added["created_by"] == "2"

    # 自己点的菜可以改数量
    response = await client.put(
        f"/api/menu/orders/{order['id']}/items/{added['id']}",
        json={"quantity": 5},
        headers=auth("menu_user"),
    )
    assert response.status_code == 200, response.text
    assert next(
        item for item in response.json()["items"] if item["id"] == added["id"]
    )["quantity"] == 5

    # 但不能改别人点的菜
    response = await client.put(
        f"/api/menu/orders/{order['id']}/items/{first_item_id}",
        json={"quantity": 9},
        headers=auth("menu_user"),
    )
    assert response.status_code == 403

    # 可以去掉自己点的菜
    response = await client.delete(
        f"/api/menu/orders/{order['id']}/items/{added['id']}",
        headers=auth("menu_user"),
    )
    assert response.status_code == 200
    assert response.json()["dish_count"] == 1

    # 创建者可以删除整张菜单
    response = await client.delete(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_admin")
    )
    assert response.status_code == 200
    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_admin")
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_order_sharing_invariants(
    client: AsyncClient, menu_accounts
):
    """菜单的 personal / 组内共享 / 指定共享切换遵守共享不变量"""
    dish = await create_dish(client)

    order = await create_order(
        client,
        "menu_admin",
        [{"dish_id": dish["id"], "quantity": 1}],
        scope="personal",
    )
    assert order["scope"] == "personal"
    assert order["shared_with"] == []
    assert order["group_id"] is None

    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_user")
    )
    assert response.status_code == 403

    # 改为组内共享
    response = await client.put(
        f"/api/menu/orders/{order['id']}",
        json={"scope": "shared"},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["scope"] == "shared"
    assert updated["shared_with"] == []
    assert updated["group_id"] == 1

    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_user")
    )
    assert response.status_code == 200

    # 改为指定共享
    response = await client.put(
        f"/api/menu/orders/{order['id']}",
        json={"shared_with": ["2"]},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200
    targeted = response.json()
    assert targeted["shared_with"] == ["2"]
    assert targeted["group_id"] is None

    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_user")
    )
    assert response.status_code == 200
    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_outsider")
    )
    assert response.status_code == 403

    # 改回个人
    response = await client.put(
        f"/api/menu/orders/{order['id']}",
        json={"scope": "personal"},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200
    assert response.json()["group_id"] is None
    assert response.json()["shared_with"] == []

    response = await client.get(
        f"/api/menu/orders/{order['id']}", headers=auth("menu_user")
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_shopping_list_generation_dedupe_and_private_scope(
    client: AsyncClient, menu_accounts
):
    """菜单食材生成购物清单：按名称去重、继承菜单可见范围"""
    dish_a = await create_dish(
        client,
        name="番茄炒蛋",
        ingredients=[
            {"name": "番茄", "amount": "3个"},
            {"name": "鸡蛋", "amount": "4个"},
            {"name": "盐", "amount": None},
        ],
    )
    dish_b = await create_dish(
        client,
        name="葱花蛋汤",
        category="soup",
        ingredients=[
            {"name": "番茄", "amount": "1个"},
            {"name": "葱", "amount": "2根"},
        ],
    )

    order = await create_order(
        client,
        "menu_admin",
        [
            {"dish_id": dish_a["id"], "quantity": 2},
            {"dish_id": dish_b["id"], "quantity": 1},
        ],
        title="周末大餐",
    )

    # 已有一个未购买的番茄，应跳过
    response = await client.post(
        "/api/shopping/", json={"name": "番茄"}, headers=auth("menu_admin")
    )
    assert response.status_code == 200

    response = await client.post(
        f"/api/menu/orders/{order['id']}/shopping-list",
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["created"] == 3
    assert result["skipped_existing"] == 1
    assert result["items_without_ingredients"] == 0

    created_names = {item["name"] for item in result["items"]}
    assert created_names == {"鸡蛋", "盐", "葱"}
    for shopping_item in result["items"]:
        assert shopping_item["category"] == "offline"
        assert shopping_item["purchased"] is False
        assert shopping_item["scope"] == "shared"
        assert shopping_item["shared_with"] == []
        assert shopping_item["group_id"] == 1

    egg = next(item for item in result["items"] if item["name"] == "鸡蛋")
    assert "数量：4个" in egg["notes"]
    assert "来自菜单：周末大餐" in egg["notes"]

    # 再生成一次，全部已存在
    response = await client.post(
        f"/api/menu/orders/{order['id']}/shopping-list",
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200
    again = response.json()
    assert again["created"] == 0
    assert again["skipped_existing"] == 4

    # 个人菜单生成的食材不能泄露给同组
    private_dish = await create_dish(
        client,
        name="私房酱",
        scope="personal",
        ingredients=[{"name": "秘制豆瓣酱", "amount": "1瓶"}],
    )
    private_order = await create_order(
        client,
        "menu_admin",
        [{"dish_id": private_dish["id"], "quantity": 1}],
        title="个人小灶",
        scope="personal",
    )
    response = await client.post(
        f"/api/menu/orders/{private_order['id']}/shopping-list",
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text
    private_result = response.json()
    assert private_result["created"] == 1
    private_item = private_result["items"][0]
    assert private_item["scope"] == "personal"
    assert private_item["group_id"] is None

    response = await client.get("/api/shopping/", headers=auth("menu_user"))
    assert all(item["name"] != "秘制豆瓣酱" for item in response.json())


# ==================== Agent 工具 ====================


@pytest.fixture
def menu_tool_context(monkeypatch):
    """把 Agent 工具的数据库会话切到测试引擎，并设置当前账户上下文"""
    import backend.app.agent.tools as agent_tools
    from backend.app.agent.context import current_account_id, current_group_id

    def test_session_factory():
        return AsyncSession(test_engine, expire_on_commit=False)

    monkeypatch.setattr(agent_tools, "async_session_factory", test_session_factory)
    current_account_id.set("1")
    current_group_id.set(1)
    yield
    current_account_id.set(None)
    current_group_id.set(None)


@pytest.mark.asyncio
async def test_agent_menu_tool_flow(menu_accounts, menu_tool_context):
    """Agent 能上传菜品、点菜、生成购物清单、修改菜单标题"""
    from backend.app.agent.tools import menu_tool

    result = await menu_tool.ainvoke(
        {
            "action": "add_dish",
            "name": "番茄炒蛋",
            "category": "veg",
            "ingredients": "番茄:3个,鸡蛋:4个",
            "tags": "下饭,快手",
        }
    )
    assert "已把「番茄炒蛋」加入菜单库" in result

    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(
            select(Dish).where(Dish.name == "番茄炒蛋")
        )
        assert dish is not None
        assert dish.group_id == 1
        assert dish.created_by == "1"
        dish_id = dish.id

    result = await menu_tool.ainvoke({"action": "list_dishes"})
    assert "番茄炒蛋" in result
    assert "材料" in result

    result = await menu_tool.ainvoke(
        {
            "action": "create_order",
            "title": "Agent 菜单",
            "items": [{"dish_id": dish_id, "quantity": 2}],
        }
    )
    assert "已生成菜单「Agent 菜单」" in result

    async with AsyncSession(test_engine) as session:
        order = await session.scalar(
            select(DishOrder).where(DishOrder.title == "Agent 菜单")
        )
        assert order is not None
        assert order.scope == "shared"
        assert order.group_id == 1
        order_id = order.id

    result = await menu_tool.ainvoke(
        {"action": "generate_shopping_list", "order_id": order_id}
    )
    assert "已生成购物清单" in result

    async with AsyncSession(test_engine) as session:
        shopping_names = {
            item.name
            for item in (
                await session.execute(select(ShoppingItem))
            ).scalars().all()
        }
        assert {"番茄", "鸡蛋"} <= shopping_names

    result = await menu_tool.ainvoke(
        {"action": "update_order", "order_id": order_id, "title": "Agent 菜单（已更新）"}
    )
    assert "已更新菜单" in result

    # 被指定共享的同组成员可以在 Agent 里看到这张菜单
    from backend.app.agent.context import current_account_id

    current_account_id.set("2")
    result = await menu_tool.ainvoke(
        {"action": "get_order", "order_id": order_id}
    )
    assert "Agent 菜单（已更新）" in result
    assert "番茄炒蛋" in result


@pytest.mark.asyncio
async def test_agent_dish_management_is_group_wide(
    menu_accounts, menu_tool_context
):
    """Agent 侧同组任何成员都能修改/删除别人上传的菜品，外组不行"""
    from backend.app.agent.context import current_account_id, current_group_id
    from backend.app.agent.tools import menu_tool

    result = await menu_tool.ainvoke({"action": "add_dish", "name": "家人A的菜"})
    assert "已把「家人A的菜」加入菜单库" in result

    async with AsyncSession(test_engine) as session:
        dish = await session.scalar(select(Dish).where(Dish.name == "家人A的菜"))
        assert dish is not None
        assert dish.group_id == 1
        dish_id = dish.id

    # 外组用户既不能修改也不能删除
    current_account_id.set("5")
    current_group_id.set(2)
    result = await menu_tool.ainvoke(
        {"action": "update_dish", "dish_id": dish_id, "name": "别家人改的"}
    )
    assert "无权修改此菜品" in result
    result = await menu_tool.ainvoke(
        {"action": "delete_dish", "dish_id": dish_id}
    )
    assert "无权删除此菜品" in result

    # 同组另一位普通成员可以修改并删除
    current_account_id.set("6")
    current_group_id.set(1)
    result = await menu_tool.ainvoke(
        {"action": "update_dish", "dish_id": dish_id, "name": "家人B改的菜"}
    )
    assert "已更新菜品「家人B改的菜」" in result

    async with AsyncSession(test_engine) as session:
        updated = await session.get(Dish, dish_id)
        assert updated is not None
        assert updated.group_id == 1
        assert updated.created_by == "1"

    result = await menu_tool.ainvoke(
        {"action": "delete_dish", "dish_id": dish_id}
    )
    assert "已从菜单库删除" in result


# ==================== 图片上传 ====================

# 只校验文件头，后端按魔数识别格式，不要求完整的图片文件
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 128
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 128
GIF_BYTES = b"GIF89a" + b"\x00" * 128
_WEBP_PAYLOAD = b"WEBP" + b"\x00" * 128
WEBP_BYTES = b"RIFF" + len(_WEBP_PAYLOAD).to_bytes(4, "little") + _WEBP_PAYLOAD
# RIFF 容器但不是 WebP（WAV），应被拒绝
WAVE_BYTES = b"RIFF" + (128).to_bytes(4, "little") + b"WAVE" + b"\x00" * 128


def _patch_files_dir(monkeypatch, tmp_path):
    """把上传目录指到临时目录，避免污染 ./data/files"""
    from backend.app.routers import menu as menu_router

    monkeypatch.setattr(
        menu_router,
        "get_settings",
        lambda: SimpleNamespace(FILES_DIR=str(tmp_path)),
    )
    return menu_router


@pytest.mark.asyncio
async def test_upload_image_detects_format_from_magic_bytes(
    client: AsyncClient, menu_accounts, tmp_path, monkeypatch
):
    """安卓端常把 MIME 报成 octet-stream/text-plain，应按文件头正常接收"""
    _patch_files_dir(monkeypatch, tmp_path)

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("photo.jpg", JPEG_BYTES, "application/octet-stream")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["url"].startswith("/files/menu/")
    assert body["url"].endswith(".jpg")
    assert (tmp_path / "menu" / body["filename"]).read_bytes() == JPEG_BYTES

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("photo.png", PNG_BYTES, "text/plain")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["url"].endswith(".png")

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("photo.webp", WEBP_BYTES, "image/jpg")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["url"].endswith(".webp")

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("photo.gif", GIF_BYTES, "application/octet-stream")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["url"].endswith(".gif")


@pytest.mark.asyncio
async def test_upload_image_rejects_riff_without_webp(
    client: AsyncClient, menu_accounts, tmp_path, monkeypatch
):
    """RIFF 容器（如 WAV）不能仅凭 RIFF 头就当成 WebP"""
    _patch_files_dir(monkeypatch, tmp_path)

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("sound.webp", WAVE_BYTES, "image/webp")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 415


@pytest.mark.asyncio
async def test_upload_image_rejects_non_image(
    client: AsyncClient, menu_accounts, tmp_path, monkeypatch
):
    _patch_files_dir(monkeypatch, tmp_path)

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("fake.jpg", b"not an image at all", "image/jpeg")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 415
    assert "只支持" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_image_rejects_empty_file(
    client: AsyncClient, menu_accounts, tmp_path, monkeypatch
):
    _patch_files_dir(monkeypatch, tmp_path)

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("empty.jpg", b"", "image/jpeg")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_upload_image_rejects_oversized_file(
    client: AsyncClient, menu_accounts, tmp_path, monkeypatch
):
    menu_router = _patch_files_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(menu_router, "MAX_UPLOAD_BYTES", 100)

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("big.jpg", JPEG_BYTES + b"\x00" * 200, "image/jpeg")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_upload_image_size_boundary(
    client: AsyncClient, menu_accounts, tmp_path, monkeypatch
):
    """恰好等于上限应接受，多 1 字节应 413"""
    menu_router = _patch_files_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(menu_router, "MAX_UPLOAD_BYTES", 100)
    exact = b"\xff\xd8\xff" + b"\x00" * 97  # 100 字节
    assert len(exact) == 100

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("exact.jpg", exact, "image/jpeg")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        "/api/menu/upload",
        files={"file": ("over.jpg", exact + b"\x00", "image/jpeg")},
        headers=auth("menu_admin"),
    )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_upload_image_requires_auth(client: AsyncClient):
    response = await client.post(
        "/api/menu/upload",
        files={"file": ("photo.jpg", JPEG_BYTES, "image/jpeg")},
    )
    assert response.status_code == 401


# ==================== 今天吃什么（菜品推荐） ====================


@pytest.mark.asyncio
async def test_recommend_balances_categories_and_is_deterministic(
    client: AsyncClient, menu_accounts
):
    """推荐按「荤 + 素 + 汤」搭配；同一天同一批次结果确定"""
    await create_dish(client, name="红烧肉", category="meat", tags=["下饭"])
    await create_dish(client, name="清炒时蔬", category="veg", tags=["清淡"])
    await create_dish(client, name="番茄蛋汤", category="soup", tags=["清淡"])
    await create_dish(client, name="米饭", category="staple", tags=[])

    resp = await client.get("/api/menu/recommend?count=3", headers=auth("menu_user"))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] == 3
    assert data["limited"] is False
    assert [item["slot"] for item in data["items"]] == ["meat", "veg", "soup"]
    assert {item["dish"]["name"] for item in data["items"]} == {
        "红烧肉",
        "清炒时蔬",
        "番茄蛋汤",
    }
    for item in data["items"]:
        assert item["dish"]["available"] is True
        assert item["slot_label"]
        assert item["reason"]
        assert "dish" in item

    again = (
        await client.get("/api/menu/recommend?count=3", headers=auth("menu_user"))
    ).json()
    assert [i["dish"]["id"] for i in again["items"]] == [
        i["dish"]["id"] for i in data["items"]
    ]

    # 只推荐 2 道时是 荤 + 素
    two = (
        await client.get("/api/menu/recommend?count=2&attempt=1", headers=auth("menu_user"))
    ).json()
    assert [item["slot"] for item in two["items"]] == ["meat", "veg"]


@pytest.mark.asyncio
async def test_recommend_avoids_recent_orders_and_excluded_ids(
    client: AsyncClient, menu_accounts
):
    """最近点过的菜会被避开；exclude_ids 让「换一批」换掉上一批"""
    old_meat = await create_dish(
        client,
        name="宫保鸡丁",
        category="meat",
        ingredients=[{"name": "鸡肉", "amount": "300g"}],
    )
    new_meat = await create_dish(
        client,
        name="回锅肉",
        category="meat",
        ingredients=[{"name": "五花肉", "amount": "300g"}],
    )
    veg = await create_dish(client, name="清炒时蔬", category="veg")
    soup = await create_dish(client, name="紫菜蛋花汤", category="soup")

    # 今天点过宫保鸡丁
    await create_order(
        client, "menu_admin", [{"dish_id": old_meat["id"], "quantity": 1}]
    )

    data = (
        await client.get("/api/menu/recommend?count=3", headers=auth("menu_admin"))
    ).json()
    by_slot = {item["slot"]: item for item in data["items"]}
    assert by_slot["meat"]["dish"]["id"] == new_meat["id"]
    assert by_slot["veg"]["dish"]["id"] == veg["id"]
    assert by_slot["soup"]["dish"]["id"] == soup["id"]

    # 上一批全部排除后再换一批：肉类没有别的选择，会换回不太常点的宫保鸡丁
    excluded = ",".join(str(item["dish"]["id"]) for item in data["items"])
    next_data = (
        await client.get(
            f"/api/menu/recommend?count=2&attempt=1&exclude_ids={excluded}",
            headers=auth("menu_admin"),
        )
    ).json()
    assert next_data["items"][0]["dish"]["id"] == old_meat["id"]
    assert any(item["dish"]["id"] == veg["id"] for item in next_data["items"])
    assert "没能完全避开" in (next_data["message"] or "")


@pytest.mark.asyncio
async def test_recommend_edge_cases(client: AsyncClient, menu_accounts):
    """下架菜不推荐；菜少时提示 limited；无组 / 外组拿不到推荐；参数校验"""
    await create_dish(client, name="番茄炒蛋", category="veg")
    await create_dish(client, name="下架的菜", category="meat", available=False)

    data = (
        await client.get("/api/menu/recommend?count=3", headers=auth("menu_user"))
    ).json()
    assert data["limited"] is True
    assert data["count"] == 1
    assert [item["dish"]["name"] for item in data["items"]] == ["番茄炒蛋"]
    assert "只有 1 道" in (data["message"] or "")

    resp = await client.get("/api/menu/recommend", headers=auth("menu_outsider"))
    assert resp.status_code == 200
    assert resp.json()["items"] == []
    assert "家庭组" in (resp.json()["message"] or "")

    resp = await client.get(
        "/api/menu/recommend", headers=auth("menu_other_family")
    )
    assert resp.status_code == 200
    assert resp.json()["items"] == []

    assert (
        await client.get("/api/menu/recommend?count=0", headers=auth("menu_user"))
    ).status_code == 422
    assert (
        await client.get("/api/menu/recommend?count=7", headers=auth("menu_user"))
    ).status_code == 422
    assert (
        await client.get(
            "/api/menu/recommend?exclude_ids=a,b", headers=auth("menu_user")
        )
    ).status_code == 422
    assert (await client.get("/api/menu/recommend")).status_code == 401


@pytest.mark.asyncio
async def test_agent_menu_tool_recommend(menu_accounts, menu_tool_context):
    """Agent 的 menu_tool 支持 recommend 动作，并返回可继续点菜的菜品 ID"""
    from backend.app.agent.tools import menu_tool

    for name, category in (("红烧肉", "meat"), ("清炒时蔬", "veg"), ("番茄蛋汤", "soup")):
        result = await menu_tool.ainvoke(
            {"action": "add_dish", "name": name, "category": category}
        )
        assert "已把" in result

    result = await menu_tool.ainvoke({"action": "recommend", "count": 3})
    assert "今天吃什么" in result
    assert "推荐 3 道" in result
    assert "红烧肉" in result and "清炒时蔬" in result and "番茄蛋汤" in result
    assert "create_order" in result

    result = await menu_tool.ainvoke({"action": "recommend", "count": 2, "attempt": 1})
    assert "推荐 2 道" in result

    result = await menu_tool.ainvoke({"action": "recommend", "exclude_ids": "a"})
    assert "exclude_ids" in result
