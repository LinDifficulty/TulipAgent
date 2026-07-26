"""租房水电模型"""
from datetime import datetime, date, timezone
from typing import Optional
from sqlalchemy import String, Date, DateTime, Integer, Float, Text, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from ..database import Base


class MeterReading(Base):
    """抄表记录表 - 每次抄表的数据，支持多次记录"""
    __tablename__ = "meter_readings"
    __table_args__ = (
        UniqueConstraint('created_by', 'reading_date', name='uq_user_reading_date'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reading_date: Mapped[date] = mapped_column(Date, nullable=False)
    electricity_reading: Mapped[float] = mapped_column(Float, nullable=False)
    cold_water_reading: Mapped[float] = mapped_column(Float, nullable=False)
    hot_water_reading: Mapped[float] = mapped_column(Float, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 可见范围 (personal: 仅自己可见, shared: 组内/指定用户共享)
    scope: Mapped[str] = mapped_column(String(20), default="shared")
    # 指定共享用户 ID 列表 (JSON 数组字符串)
    shared_with: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def __repr__(self):
        return f"<MeterReading {self.id}: {self.reading_date} E={self.electricity_reading} C={self.cold_water_reading} H={self.hot_water_reading}>"
