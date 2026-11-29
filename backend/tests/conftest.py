"""测试配置"""
import pytest
import asyncio
from typing import AsyncGenerator
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from backend.app.database import Base, get_db
from backend.app.main import app

# 测试数据库 URL
TEST_DATABASE_URL = "sqlite+aiosqlite:///./data/sqlite/test.db"

# 创建测试引擎
# NullPool：pytest 每个用例可能使用新的事件循环，连接池复用旧循环的连接
# 会触发 MissingGreenlet，测试期间不做连接复用更稳定。
test_engine = create_async_engine(TEST_DATABASE_URL, echo=True, poolclass=NullPool)

# 创建会话工厂
async def get_test_session():
    async with AsyncSession(test_engine) as session:
        yield session


@pytest.fixture(scope="session")
def event_loop():
    """创建事件循环"""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
async def setup_database():
    """设置测试数据库（先清空，避免上次异常退出残留数据导致主键冲突）"""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """获取测试数据库会话（与生产 async_session_factory 一致）"""
    async with AsyncSession(test_engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """获取测试客户端"""

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


@pytest.fixture
async def auth_headers(db_session: AsyncSession) -> dict[str, str]:
    """创建测试账户并返回其认证头。

    早期测试（test_events/test_todos/test_chat）写于 token 认证引入之前，
    而默认管理员只在 FastAPI lifespan 中创建（ASGITransport 不触发），
    故需手动向测试库写入账户。
    """
    from backend.app.models.account import Account

    account = Account(id=1, token="test_token", nickname="测试用户", role="admin", group_id=None)
    db_session.add(account)
    await db_session.commit()
    return {"Authorization": "Bearer test_token"}
