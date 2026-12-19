"""工作台偏好接口测试 — 按账号持久化模块顺序与显隐状态"""
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.account import Account
from backend.app.models.workbench_preference import WorkbenchPreference

PREFERENCES_URL = "/api/workbench/preferences"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def other_account(db_session: AsyncSession) -> dict[str, str]:
    """第二个账号，用于验证偏好按账号隔离"""
    db_session.add(
        Account(id=2, token="other_token", nickname="另一个用户", role="user")
    )
    await db_session.commit()
    return auth("other_token")


async def all_rows(db_session: AsyncSession) -> list[WorkbenchPreference]:
    result = await db_session.execute(select(WorkbenchPreference))
    return list(result.scalars().all())


# ==================== 读取 / 保存 / 整体替换 ====================


async def test_get_returns_null_when_never_saved(client: AsyncClient, auth_headers):
    """从未保存过偏好时 modules 为 null（与已保存的空列表 [] 区分），由前端补齐默认模块"""
    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == {"modules": None}


async def test_put_then_get_round_trips_order_and_flags(
    client: AsyncClient, auth_headers
):
    """保存后读取：顺序、隐藏状态以及未来新增的合法未知模块都原样保留"""
    modules = [
        {"key": "todos", "visible": True},
        {"key": "events", "visible": False},
        {"key": "certificates", "visible": True},
        {"key": "menu", "visible": False},
    ]

    response = await client.put(
        PREFERENCES_URL, json={"modules": modules}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": modules}

    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": modules}


async def test_visible_defaults_to_true_when_omitted(
    client: AsyncClient, auth_headers
):
    """条目省略 visible 时默认显示"""
    response = await client.put(
        PREFERENCES_URL,
        json={"modules": [{"key": "events"}, {"key": "todos", "visible": False}]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    expected = {
        "modules": [
            {"key": "events", "visible": True},
            {"key": "todos", "visible": False},
        ]
    }
    assert response.json() == expected

    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.json() == expected


async def test_second_put_replaces_list_and_keeps_single_row(
    client: AsyncClient, db_session: AsyncSession, auth_headers
):
    """再次保存是整体替换，且同一账号在表中只有一行"""
    first = [
        {"key": "events", "visible": True},
        {"key": "todos", "visible": False},
    ]
    second = [
        {"key": "menu", "visible": True},
        {"key": "events", "visible": False},
    ]

    response = await client.put(
        PREFERENCES_URL, json={"modules": first}, headers=auth_headers
    )
    assert response.status_code == 200, response.text

    response = await client.put(
        PREFERENCES_URL, json={"modules": second}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": second}

    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.json() == {"modules": second}

    rows = await all_rows(db_session)
    assert len(rows) == 1
    assert rows[0].account_id == 1
    assert rows[0].modules == second


async def test_put_empty_list_clears_saved_modules(
    client: AsyncClient, auth_headers
):
    """PUT 空列表会清空已保存的模块配置"""
    response = await client.put(
        PREFERENCES_URL,
        json={"modules": [{"key": "events", "visible": True}]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text

    response = await client.put(
        PREFERENCES_URL, json={"modules": []}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": []}

    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.json() == {"modules": []}


async def test_preferences_are_isolated_per_account(
    client: AsyncClient,
    db_session: AsyncSession,
    auth_headers,
    other_account,
):
    """偏好按账号隔离：一个账号的保存/清空不影响另一个账号"""
    first = [{"key": "events", "visible": True}]
    second = [{"key": "todos", "visible": False}]

    response = await client.put(
        PREFERENCES_URL, json={"modules": first}, headers=auth_headers
    )
    assert response.status_code == 200, response.text

    # 第二个账号从未保存过
    response = await client.get(PREFERENCES_URL, headers=other_account)
    assert response.status_code == 200
    assert response.json() == {"modules": None}

    response = await client.put(
        PREFERENCES_URL, json={"modules": second}, headers=other_account
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": second}

    # 第一个账号的配置不受影响
    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.json() == {"modules": first}

    rows = await all_rows(db_session)
    assert len(rows) == 2
    assert {row.account_id for row in rows} == {1, 2}


async def test_deleting_account_removes_saved_preferences(
    client: AsyncClient,
    db_session: AsyncSession,
    auth_headers,
    other_account,
):
    """管理员删除账号时同步清理其工作台偏好，避免残留配置被复用 ID 的新账号继承"""
    response = await client.put(
        PREFERENCES_URL,
        json={"modules": [{"key": "events", "visible": False}]},
        headers=other_account,
    )
    assert response.status_code == 200, response.text

    response = await client.delete("/api/admin/accounts/2", headers=auth_headers)
    assert response.status_code == 200, response.text

    rows = await all_rows(db_session)
    assert rows == []


# ==================== 校验 ====================


async def test_missing_modules_field_rejected(client: AsyncClient, auth_headers):
    """PUT 缺少 modules 字段时返回 422，不能静默当作清空配置"""
    response = await client.put(
        PREFERENCES_URL,
        json={"modules": [{"key": "events", "visible": True}]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text

    for body in ({}, {"module": [{"key": "events", "visible": True}]}):
        response = await client.put(
            PREFERENCES_URL, json=body, headers=auth_headers
        )
        assert response.status_code == 422

    # 原有配置不受影响
    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.json() == {
        "modules": [{"key": "events", "visible": True}]
    }


async def test_duplicate_keys_rejected(client: AsyncClient, auth_headers):
    """重复模块 key 返回 422，并给出中文提示"""
    response = await client.put(
        PREFERENCES_URL,
        json={
            "modules": [
                {"key": "events", "visible": True},
                {"key": "todos", "visible": True},
                {"key": "events", "visible": False},
            ]
        },
        headers=auth_headers,
    )
    assert response.status_code == 422
    assert "模块配置中存在重复的模块" in response.text


@pytest.mark.parametrize(
    "bad_key",
    ["", "Events", "bad key", "1events", "events!", "中文", "a" * 65],
)
async def test_invalid_module_key_rejected(
    client: AsyncClient, auth_headers, bad_key: str
):
    """key 为空、大写、含空格、数字开头或超长等非法格式都返回 422"""
    response = await client.put(
        PREFERENCES_URL,
        json={"modules": [{"key": bad_key, "visible": True}]},
        headers=auth_headers,
    )
    assert response.status_code == 422


async def test_more_than_100_modules_rejected(client: AsyncClient, auth_headers):
    """模块数量上限为 100，超过返回 422；恰好 100 个应接受"""
    modules = [{"key": f"m{i}", "visible": True} for i in range(101)]

    response = await client.put(
        PREFERENCES_URL, json={"modules": modules}, headers=auth_headers
    )
    assert response.status_code == 422

    response = await client.put(
        PREFERENCES_URL, json={"modules": modules[:100]}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": modules[:100]}


# ==================== 认证 ====================


async def test_unauthenticated_requests_rejected(client: AsyncClient):
    """GET / PUT 都需要登录（缺少 Authorization 头返回 401）"""
    response = await client.get(PREFERENCES_URL)
    assert response.status_code == 401

    response = await client.put(PREFERENCES_URL, json={"modules": []})
    assert response.status_code == 401


# ==================== 容错与并发 ====================


async def test_get_normalizes_corrupt_stored_row(
    client: AsyncClient, db_session: AsyncSession, auth_headers
):
    """数据库里出现脏数据时 GET 仍返回 200：跳过非法/重复项，visible 仅 false 算隐藏"""
    corrupt = [
        "oops",
        None,
        123,
        {"visible": False},
        {"key": 123, "visible": True},
        {"key": "Events", "visible": True},
        {"key": "bad key", "visible": True},
        {"key": "a" * 65, "visible": True},
        {"key": "events", "visible": False},
        {"key": "events", "visible": True},
        {"key": "events", "visible": True},
        {"key": "todos"},
        {"key": "tasks", "visible": 0},
        {"key": "menu", "visible": True},
    ]
    db_session.add(WorkbenchPreference(account_id=1, modules=corrupt))
    await db_session.commit()

    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "modules": [
            {"key": "events", "visible": False},
            {"key": "todos", "visible": True},
            {"key": "tasks", "visible": True},
            {"key": "menu", "visible": True},
        ]
    }


async def test_get_handles_non_list_stored_modules(
    client: AsyncClient, db_session: AsyncSession, auth_headers
):
    """存储的 modules 不是列表时按空列表处理，不返回 500"""
    db_session.add(WorkbenchPreference(account_id=1, modules={"key": "events"}))
    await db_session.commit()

    response = await client.get(PREFERENCES_URL, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": []}


async def test_put_recovers_from_concurrent_insert_race(
    client: AsyncClient, db_session: AsyncSession, auth_headers, monkeypatch
):
    """并发插入同一账号时：首次 SELECT 未看到冲突行，INSERT 冲突后回滚并改为更新"""
    from backend.app.routers import workbench as workbench_router

    db_session.add(
        WorkbenchPreference(
            account_id=1, modules=[{"key": "events", "visible": False}]
        )
    )
    await db_session.commit()

    real_get_preference = workbench_router._get_preference
    calls = {"count": 0}

    async def miss_first(db, account_id):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return await real_get_preference(db, account_id)

    monkeypatch.setattr(workbench_router, "_get_preference", miss_first)

    modules = [
        {"key": "todos", "visible": True},
        {"key": "menu", "visible": False},
    ]
    response = await client.put(
        PREFERENCES_URL, json={"modules": modules}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": modules}
    assert calls["count"] == 2

    rows = await all_rows(db_session)
    assert len(rows) == 1
    assert rows[0].account_id == 1
    assert rows[0].modules == modules
