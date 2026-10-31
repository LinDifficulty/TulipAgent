"""菜品模型（菜单库）"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Dish(Base):
    """菜单库中的一道菜，支持共享"""
    __tablename__ = "dishes"
    __table_args__ = (
        Index("ix_dishes_group_category", "group_id", "category"),
        Index("ix_dishes_creator", "created_by"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 分类：meat=荤菜, veg=素菜, soup=汤羹, staple=主食, cold=凉菜,
    #       dessert=甜点, drink=饮品, other=其他
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 图片地址，形如 /files/menu/xxx.jpg
    image_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # 食材 JSON 数组字符串，如 '[{"name":"番茄","amount":"3个"}]'
    ingredients: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 标签 JSON 数组字符串，如 '["下饭","微辣"]'
    tags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 是否可点：下架后不在点菜页展示，但历史菜单不受影响
    available: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # 可见范围：personal=仅自己可见, shared=组内/指定用户共享
    scope: Mapped[str] = mapped_column(String(20), default="shared")
    # 指定共享用户 ID 列表 (JSON 数组字符串)
    shared_with: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<Dish {self.id}: {self.name} [{self.category}]>"
