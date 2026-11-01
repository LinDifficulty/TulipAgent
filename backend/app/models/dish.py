"""菜品模型（菜单库）"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Dish(Base):
    """菜单库中的一道菜 — 只归属家庭组，不绑定用户。

    组内所有账号都可以上传，也都可以修改/删除任何一道菜；
    `created_by` 只记录上传者，不参与权限判断。
    """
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

    # 上传者账号 ID，仅作记录，不参与可见性/修改权限判断
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    # 菜品只归属家庭组：同组成员可见、可改
    group_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user_groups.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<Dish {self.id}: {self.name} [{self.category}]>"
