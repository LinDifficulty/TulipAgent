"""购物清单模型"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, DateTime, Integer, Text, Boolean, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from ..database import Base


class ShoppingItem(Base):
    """购物清单表 - 分为网购和线下两类，无时间字段，支持共享"""
    __tablename__ = "shopping_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 分类：online=网购, offline=线下
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="offline")
    # 是否已购买
    purchased: Mapped[bool] = mapped_column(Boolean, default=False)
    # 可见范围：personal=仅自己可见, shared=组内/指定用户共享
    scope: Mapped[str] = mapped_column(String(20), default="shared")
    # 指定共享用户 ID 列表 (JSON 数组字符串，如 '["1","2"]')
    shared_with: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<ShoppingItem {self.id}: {self.name} [{self.category}]>"
