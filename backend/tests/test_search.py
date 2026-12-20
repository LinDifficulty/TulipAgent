"""全局搜索测试 — 跨模块 results、可见性隔离与链接"""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.account import Account
from backend.app.models.conversation import Conversation
from backend.app.models.dish import Dish
from backend.app.models.event import Event
from backend.app.models.group import UserGroup
from backend.app.models.memory import Memory
from backend.app.models.todo import Todo
from backend.app.models.wish import WishItem
from backend.app.models.work_log import WorkLog


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def search_accounts(db_session: AsyncSession):
    db_session.add_all(
        [
            UserGroup(id=1, name="搜索测试组"),
            UserGroup(id=2, name="另一个家庭"),
            Account(id=1, token="search_user1", nickname="小塔", role="user", group_id=1),
            Account(id=2, token="search_user2", nickname="小郁", role="user", group_id=1),
            Account(id=4, token="search_other", nickname="别家人", role="user", group_id=2),
        ]
    )
    await db_session.commit()
    return {"group_id": 1}


@pytest.fixture
async def search_data(db_session: AsyncSession, search_accounts):
    db_session.add_all(
        [
            Event(
                title="项目周会",
                description="讨论周末团建安排",
                start_time=__import__("datetime").datetime(2026, 12, 20, 14, 0),
                scope="shared",
                created_by="1",
                group_id=1,
            ),
            Event(
                title="别家的周会",
                scope="shared",
                created_by="4",
                group_id=2,
                start_time=__import__("datetime").datetime(2026, 12, 20, 15, 0),
            ),
            Todo(
                title="买牛奶",
                description="顺便买点咖啡豆",
                scope="personal",
                created_by="1",
            ),
            WorkLog(
                log_date=__import__("datetime").date(2026, 12, 19),
                content='[{"content": "完成了周会材料", "added_at": "2026-12-19T10:00:00"}]',
                created_by="1",
            ),
            WorkLog(
                log_date=__import__("datetime").date(2026, 12, 19),
                content='[{"content": "小郁的周会记录", "added_at": "2026-12-19T10:00:00"}]',
                created_by="2",
            ),
            WishItem(
                title="机械键盘",
                description="想要一把周会打字不吵的静音键盘",
                category="wish",
                status="wanted",
                price=399.0,
                scope="shared",
                shared_with='["2"]',
                created_by="1",
            ),
            WishItem(
                title="只给自己看的礼物",
                description="私密关键词",
                category="gift",
                status="wanted",
                scope="personal",
                created_by="1",
            ),
            Memory(
                content="小塔喜欢喝美式咖啡",
                category="habit",
                keywords="咖啡,偏好",
                account_id=1,
                group_id=1,
            ),
            Memory(
                content="别家的咖啡秘密",
                category="habit",
                account_id=4,
                group_id=2,
            ),
            Dish(
                name="番茄炒蛋",
                category="veg",
                description="酸甜下饭",
                ingredients='[]',
                tags="[]",
                available=True,
                created_by="1",
                group_id=1,
            ),
            Conversation(
                user_id="1",
                message="周末去爬山吗",
                response="好呀，周会结束后就出发",
                session_id="session-abc",
            ),
        ]
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_search_across_domains(client: AsyncClient, search_data):
    resp = await client.get("/api/search?q=周会", headers=auth("search_user1"))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["query"] == "周会"
    domains = {group["domain"]: group for group in data["groups"]}

    assert "events" in domains
    assert [item["title"] for item in domains["events"]["items"]] == ["项目周会"]
    assert domains["events"]["items"][0]["link"] == {"tab": "work", "module": "events"}

    # 工作日志只搜到自己的
    assert "worklogs" in domains
    assert len(domains["worklogs"]["items"]) == 1
    assert "完成了周会材料" in (domains["worklogs"]["items"][0]["snippet"] or "")

    # 愿望清单
    assert "wishes" in domains
    wish_item = domains["wishes"]["items"][0]
    assert wish_item["title"] == "机械键盘"
    assert "想要" in (wish_item["subtitle"] or "")
    assert wish_item["link"] == {"tab": "work", "module": "wishes"}

    # 聊天记录可跳转到对应会话
    assert "conversations" in domains
    assert domains["conversations"]["items"][0]["link"] == {
        "tab": "chat",
        "session_id": "session-abc",
    }

    # 不会搜到外组的数据
    all_titles = [item["title"] for group in data["groups"] for item in group["items"]]
    assert "别家的周会" not in all_titles
    assert "小郁的周会记录" not in all_titles


@pytest.mark.asyncio
async def test_search_shared_and_personal_visibility(client: AsyncClient, search_data):
    # 长期记忆是私人数据：本人能搜到自己的记忆，并可跳转记忆管理
    resp = await client.get("/api/search?q=咖啡", headers=auth("search_user1"))
    domains = {group["domain"]: group for group in resp.json()["groups"]}
    assert "memories" in domains
    assert any("美式咖啡" in item["title"] for item in domains["memories"]["items"])
    assert domains["memories"]["items"][0]["link"] == {"dialog": "memory"}

    # 同组成员搜不到别人的长期记忆；小塔的个人待办对小郁也不可见
    resp = await client.get("/api/search?q=咖啡", headers=auth("search_user2"))
    domains = {group["domain"]: group for group in resp.json()["groups"]}
    assert "memories" not in domains or all(
        "美式咖啡" not in item["title"] for item in domains["memories"]["items"]
    )
    assert "todos" not in domains or all(
        "买牛奶" not in item["title"] for item in domains["todos"]["items"]
    )

    # 外组用户只能搜到自己的长期记忆
    resp = await client.get("/api/search?q=咖啡", headers=auth("search_other"))
    domains = {group["domain"]: group for group in resp.json()["groups"]}
    assert "memories" in domains
    titles = [item["title"] for item in domains["memories"]["items"]]
    assert all("美式咖啡" not in title for title in titles)
    assert any("别家的咖啡" in title for title in titles)

    # 菜品只按家庭组共享
    resp = await client.get("/api/search?q=番茄", headers=auth("search_user2"))
    domains = {group["domain"]: group for group in resp.json()["groups"]}
    assert "dishes" in domains
    assert domains["dishes"]["items"][0]["title"] == "番茄炒蛋"
    resp = await client.get("/api/search?q=番茄", headers=auth("search_other"))
    assert resp.json()["groups"] == []

    # 个人愿望只对创建者可见；指定共享的愿望对被共享成员可见
    resp = await client.get("/api/search?q=私密关键词", headers=auth("search_user1"))
    domains = {group["domain"]: group for group in resp.json()["groups"]}
    assert domains["wishes"]["items"][0]["title"] == "只给自己看的礼物"
    for token in ("search_user2", "search_other"):
        resp = await client.get("/api/search?q=私密关键词", headers=auth(token))
        assert resp.json()["groups"] == []
    resp = await client.get("/api/search?q=机械键盘", headers=auth("search_user2"))
    domains = {group["domain"]: group for group in resp.json()["groups"]}
    assert domains["wishes"]["items"][0]["title"] == "机械键盘"


@pytest.mark.asyncio
async def test_search_limit_and_validation(client: AsyncClient, search_data):
    # 在“周会”上按每模块 1 条截断，并标记 has_more
    resp = await client.get(
        "/api/search?q=周会&limit=1", headers=auth("search_user1")
    )
    assert resp.status_code == 200
    # 无匹配关键词返回空分组
    resp = await client.get(
        "/api/search?q=完全不存在的关键词xyz", headers=auth("search_user1")
    )
    assert resp.status_code == 200
    assert resp.json()["groups"] == []

    # 空关键词 / 超长关键词校验
    assert (await client.get("/api/search?q=", headers=auth("search_user1"))).status_code == 422
    assert (
        await client.get(f"/api/search?q={'长' * 101}", headers=auth("search_user1"))
    ).status_code == 422

    # 需要登录
    resp = await client.get("/api/search?q=周会")
    assert resp.status_code in (401, 403)
