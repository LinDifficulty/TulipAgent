"""消息通知模型"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, DateTime, Integer, Text, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from ..database import Base


class Notification(Base):
    """站内消息通知表 — 提醒 / 系统消息，按接收账号隔离

    dedupe_key 用于定时提醒去重（同一账号 + 同一 key 只生成一条），
    例如 ``event:3:202612191430``；普通通知可以不填（SQLite 唯一索引允许多个 NULL）。
    """
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("account_id", "dedupe_key", name="uq_notification_account_dedupe"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 接收通知的账号
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.id"), nullable=False, index=True)
    # 类型：event / todo / anniversary / task / share / system
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="system")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 点击通知后的跳转信息（JSON），如 {"tab": "work", "module": "events"}
    link: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 去重键（同一账号下唯一）
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    # 已读时间（UTC），为空表示未读
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Notification {self.id}: account={self.account_id} {self.title[:20]}>"
