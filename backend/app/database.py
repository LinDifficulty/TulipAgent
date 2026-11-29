"""数据库配置"""
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# 创建异步引擎
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    future=True,
)

# 创建异步会话工厂
async_session_factory = sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """ORM 基类"""
    pass


async def get_db() -> AsyncSession:
    """获取数据库会话"""
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db():
    """初始化数据库（含自动迁移）"""
    async with engine.begin() as conn:
        # 创建新表
        await conn.run_sync(Base.metadata.create_all)
        # 自动迁移：给已有表添加 group_id 列
        from sqlalchemy import text
        for table in ("events", "todos", "packages"):
            try:
                await conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN group_id INTEGER REFERENCES user_groups(id)")
                )
            except Exception:
                logger.debug(f"Column group_id already exists on {table}, skipping")
        # 自动迁移：给 accounts 表添加 phone 列
        try:
            await conn.execute(
                text("ALTER TABLE accounts ADD COLUMN phone VARCHAR(20)")
            )
        except Exception:
            logger.debug("Column phone already exists on accounts, skipping")
        # 自动迁移：给 packages 表添加 phone 列（完整手机号，中通/顺丰等需要）
        try:
            await conn.execute(
                text("ALTER TABLE packages ADD COLUMN phone VARCHAR(20)")
            )
        except Exception:
            logger.debug("Column phone already exists on packages, skipping")
        # 自动迁移：给 todos 表添加 deleted 列（软删除）
        try:
            await conn.execute(
                text("ALTER TABLE todos ADD COLUMN deleted BOOLEAN DEFAULT 0 NOT NULL")
            )
        except Exception:
            logger.debug("Column deleted already exists on todos, skipping")
        # 自动迁移：将 memories 表的 account_id 从 VARCHAR 改为 INTEGER（SQLite 通过重建表实现）
        try:
            # 检查列类型是否需要迁移
            info_result = await conn.execute(text("PRAGMA table_info(memories)"))
            columns = {row[1]: row[2] for row in info_result.fetchall()}
            if columns.get("account_id", "").upper() not in ("INTEGER", "INT"):
                # 重建表以修改列类型
                await conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS memories_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        content TEXT NOT NULL,
                        category VARCHAR(30) NOT NULL DEFAULT 'user_fact',
                        keywords TEXT,
                        account_id INTEGER NOT NULL REFERENCES accounts(id),
                        group_id INTEGER REFERENCES user_groups(id),
                        created_at DATETIME,
                        last_used_at DATETIME
                    )
                """))
                await conn.execute(text("""
                    INSERT INTO memories_new (id, content, category, keywords, account_id, group_id, created_at, last_used_at)
                    SELECT id, content, category, keywords, CAST(account_id AS INTEGER), group_id, created_at, last_used_at
                    FROM memories
                """))
                await conn.execute(text("DROP TABLE memories"))
                await conn.execute(text("ALTER TABLE memories_new RENAME TO memories"))
        except Exception:
            logger.warning("Memories table migration skipped (table may not exist yet)")
        # 自动迁移：给 tasks 表添加 archived 列
        try:
            await conn.execute(
                text("ALTER TABLE tasks ADD COLUMN archived BOOLEAN DEFAULT 0 NOT NULL")
            )
        except Exception:
            logger.debug("Column archived already exists on tasks, skipping")
        # 自动迁移：给 tasks 表添加 scope 列
        try:
            await conn.execute(
                text("ALTER TABLE tasks ADD COLUMN scope VARCHAR(20) DEFAULT 'shared' NOT NULL")
            )
        except Exception:
            logger.debug("Column scope already exists on tasks, skipping")
        # 自动迁移：给 tasks 表添加 shared_with 列
        try:
            await conn.execute(
                text("ALTER TABLE tasks ADD COLUMN shared_with TEXT")
            )
        except Exception:
            logger.debug("Column shared_with already exists on tasks, skipping")
        # 自动迁移：给 meter_readings 表添加 group_id 列
        try:
            await conn.execute(
                text("ALTER TABLE meter_readings ADD COLUMN group_id INTEGER REFERENCES user_groups(id)")
            )
        except Exception:
            logger.debug("Column group_id already exists on meter_readings, skipping")
        # ── 共享功能重构：为各表添加 shared_with 和 scope 列 ──
        # shared_with: 指定共享用户 ID 的 JSON 数组
        # scope: 对于原本没有 scope 的表，添加 scope 列
        shared_with_tables = [
            "todos", "packages", "anniversaries",
            "shopping_items", "events", "meter_readings",
        ]
        for table in shared_with_tables:
            try:
                await conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN shared_with TEXT")
                )
            except Exception:
                logger.debug(f"Column shared_with already exists on {table}, skipping")

        # 给原本没有 scope 的表添加 scope 列
        scope_tables = ["events", "meter_readings"]
        for table in scope_tables:
            try:
                await conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN scope VARCHAR(20) DEFAULT 'shared' NOT NULL")
                )
            except Exception:
                logger.debug(f"Column scope already exists on {table}, skipping")
        # 自动迁移：给 anniversaries 表添加 calendar_type 列（公历/农历）
        try:
            await conn.execute(
                text("ALTER TABLE anniversaries ADD COLUMN calendar_type VARCHAR(10) DEFAULT 'solar' NOT NULL")
            )
        except Exception:
            logger.debug("Column calendar_type already exists on anniversaries, skipping")
        # 自动迁移：删除 dish_orders 的遗留 status 列（家庭小馆已无状态流转）
        try:
            info_result = await conn.execute(text("PRAGMA table_info(dish_orders)"))
            columns = {row[1] for row in info_result.fetchall()}
            if "status" in columns:
                await conn.execute(text("ALTER TABLE dish_orders DROP COLUMN status"))
        except Exception:
            logger.warning("Dish orders status column migration skipped (table may not exist yet)")
        # 自动迁移：家庭小馆菜品改为「只按家庭组共享」——
        # 同组任何人都可以上传/修改，不再存在个人或指定共享，
        # 因此移除 scope / shared_with 列，并把历史菜品归到创建者当前家庭组
        try:
            info_result = await conn.execute(text("PRAGMA table_info(dishes)"))
            dish_columns = {row[1] for row in info_result.fetchall()}
            if dish_columns & {"scope", "shared_with"}:
                await conn.execute(text("DROP TABLE IF EXISTS dishes_group_only"))
                await conn.execute(text("""
                    CREATE TABLE dishes_group_only (
                        id INTEGER NOT NULL,
                        name VARCHAR(100) NOT NULL,
                        category VARCHAR(20) NOT NULL,
                        description TEXT,
                        image_url VARCHAR(500),
                        ingredients TEXT,
                        tags TEXT,
                        available BOOLEAN NOT NULL,
                        created_by VARCHAR(50) NOT NULL,
                        group_id INTEGER REFERENCES user_groups (id),
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME,
                        PRIMARY KEY (id)
                    )
                """))
                await conn.execute(text("""
                    INSERT INTO dishes_group_only (
                        id, name, category, description, image_url, ingredients,
                        tags, available, created_by, group_id, created_at, updated_at
                    )
                    SELECT
                        id, name, category, description, image_url, ingredients,
                        tags, available, created_by,
                        COALESCE(
                            group_id,
                            (SELECT a.group_id FROM accounts a
                             WHERE CAST(a.id AS TEXT) = dishes.created_by)
                        ),
                        created_at, updated_at
                    FROM dishes
                """))
                await conn.execute(text("DROP TABLE dishes"))
                await conn.execute(
                    text("ALTER TABLE dishes_group_only RENAME TO dishes")
                )
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_dishes_group_category "
                    "ON dishes (group_id, category)"
                ))
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_dishes_creator "
                    "ON dishes (created_by)"
                ))
                logger.info("Dishes migrated to group-only sharing")
        except Exception:
            logger.warning("Dishes group-only migration skipped (table may not exist yet)")
        # 自动迁移：给 conversations 表添加 attachments 列（聊天附件快照）
        try:
            await conn.execute(text("ALTER TABLE conversations ADD COLUMN attachments JSON"))
        except Exception:
            logger.debug("Column attachments already exists on conversations, skipping")
        # 自动迁移：给 conversations 表添加推理过程与思考耗时列
        try:
            await conn.execute(text("ALTER TABLE conversations ADD COLUMN reasoning TEXT"))
        except Exception:
            logger.debug("Column reasoning already exists on conversations, skipping")
        try:
            await conn.execute(text("ALTER TABLE conversations ADD COLUMN reasoning_ms INTEGER"))
        except Exception:
            logger.debug("Column reasoning_ms already exists on conversations, skipping")


async def close_db():
    """关闭数据库连接"""
    await engine.dispose()
