"""点单/生成的菜单模型"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class DishOrder(Base):
    """一次点单生成的菜单，支持共享"""
    __tablename__ = "dish_orders"
    __table_args__ = (
        Index("ix_dish_orders_group_created", "group_id", "created_at"),
        Index("ix_dish_orders_creator_created", "created_by", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 可见范围：personal=仅自己可见, shared=组内/指定用户共享
    scope: Mapped[str] = mapped_column(String(20), default="shared")
    # 指定共享用户 ID 列表 (JSON 数组字符串)
    shared_with: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<DishOrder {self.id}: {self.title}>"


class DishOrderItem(Base):
    """菜单中的一道菜（点单时快照菜名、图片和食材，菜品后续修改不影响已生成的菜单）"""
    __tablename__ = "dish_order_items"
    __table_args__ = (
        Index("ix_dish_order_items_order", "order_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("dish_orders.id", ondelete="CASCADE"), nullable=False
    )
    # 关联菜品；菜品删除或自定义菜时为 None
    dish_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("dishes.id", ondelete="SET NULL"), nullable=True
    )
    dish_name: Mapped[str] = mapped_column(String(100), nullable=False)
    image_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    # 食材快照 JSON 数组字符串
    ingredients: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 口味/做法备注，如“少辣”“不要香菜”
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 点这道菜的人
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<DishOrderItem {self.id}: {self.dish_name} ×{self.quantity}>"
