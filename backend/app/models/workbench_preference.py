"""工作台模块偏好模型"""
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class WorkbenchPreference(Base):
    """工作台模块偏好表 — 按账号保存工作台模块的顺序与显隐状态

    每个账号只有一行（account_id 唯一），modules 为有序列表，例如：
    [{"key": "events", "visible": true}, {"key": "todos", "visible": false}]

    合法的模块清单由前端维护，后端只校验 key 的格式、长度、数量与唯一性，
    以便前端新增模块时无需改动后端。
    """
    __tablename__ = "workbench_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属账号 ID（每个账号仅一条配置）
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.id"), unique=True, index=True, nullable=False
    )
    # 工作台模块配置（有序列表：key + visible）
    modules: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # 最后更新时间（UTC）
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self):
        return (
            f"<WorkbenchPreference {self.id}: account={self.account_id} "
            f"modules={len(self.modules or [])}>"
        )
