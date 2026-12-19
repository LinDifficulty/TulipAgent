"""愿望 / 礼物清单模型"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, DateTime, Integer, Text, Float, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from ..database import Base


class WishItem(Base):
    """愿望 / 礼物清单表 — 默认不共享，可选指定共享

    可见范围由 scope 决定：
    - personal（默认）：仅创建者自己可见，shared_with / group_id 均为空；
    - shared：通过 shared_with 指定共享给哪些成员（至少一位），group_id 始终为空
      （不支持组内共享，不会变成全组可见）。
    """
    __tablename__ = "wishes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 商品链接（可选）
    url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    # 预算 / 期望价格（可选）
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # 分类：wish=心愿, gift=礼物
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="wish")
    # 状态：wanted=想要, planned=已准备, received=已实现
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="wanted")

    # personal=不共享（默认，仅自己可见）/ shared=指定共享给 shared_with 中的成员
    scope: Mapped[str] = mapped_column(String(20), default="personal")
    # 指定共享用户 ID 列表（JSON 数组字符串；仅 scope=shared 时非空）
    shared_with: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<WishItem {self.id}: {self.title} [{self.status}]>"
