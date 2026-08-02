"""租房水电 API 路由"""
import json
from datetime import datetime, date, timedelta, timezone
import calendar
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.rental import MeterReading
from ..models.account import Account
from ..auth import get_current_account
from ..config import get_settings
from ._sharing_utils import (
    build_access_filter, can_access_item, can_modify_item,
    shared_with_to_json, shared_with_from_json,
)

router = APIRouter(prefix="/api/rentals", tags=["rentals"])


# ==================== 请求/响应模型 ====================

class MeterReadingCreate(BaseModel):
    reading_date: str  # YYYY-MM-DD
    electricity_reading: float
    cold_water_reading: float
    hot_water_reading: float
    notes: Optional[str] = None
    scope: str = "shared"  # personal/shared
    shared_with: Optional[list[str]] = None


class MeterReadingUpdate(BaseModel):
    reading_date: Optional[str] = None
    electricity_reading: Optional[float] = None
    cold_water_reading: Optional[float] = None
    hot_water_reading: Optional[float] = None
    notes: Optional[str] = None
    scope: Optional[str] = None
    shared_with: Optional[list[str]] = None


class MeterReadingResponse(BaseModel):
    id: int
    reading_date: date
    electricity_reading: float
    cold_water_reading: float
    hot_water_reading: float
    notes: Optional[str]
    scope: str = "shared"
    shared_with: Optional[list[str]] = None
    created_by: str
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True

    @classmethod
    def from_orm_model(cls, reading: MeterReading) -> "MeterReadingResponse":
        return cls(
            id=reading.id,
            reading_date=reading.reading_date,
            electricity_reading=reading.electricity_reading,
            cold_water_reading=reading.cold_water_reading,
            hot_water_reading=reading.hot_water_reading,
            notes=reading.notes,
            scope=reading.scope,
            shared_with=shared_with_from_json(reading.shared_with),
            created_by=reading.created_by,
            created_at=reading.created_at,
            updated_at=reading.updated_at,
        )


class MonthlyUsageItem(BaseModel):
    year: int
    month: int
    electricity_usage: float
    electricity_cost: float
    cold_water_usage: float
    cold_water_cost: float
    hot_water_usage: float
    hot_water_cost: float
    total_cost: float
    days_covered: int = 0
    days_in_month: int = 0
    is_estimated: bool = False


class MonthlyStatistics(BaseModel):
    total_months: int
    avg_electricity_usage: float
    avg_electricity_cost: float
    avg_cold_water_usage: float
    avg_cold_water_cost: float
    avg_hot_water_usage: float
    avg_hot_water_cost: float
    avg_total_cost: float
    yearly_electricity_usage: float
    yearly_cold_water_usage: float
    yearly_hot_water_usage: float
    yearly_total_cost: float


class MonthlySummaryResponse(BaseModel):
    months: list[MonthlyUsageItem]
    config: dict
    statistics: MonthlyStatistics
    estimated_month: Optional[str] = None


class RentalConfigUpdate(BaseModel):
    electricity_price: Optional[float] = None
    cold_water_price: Optional[float] = None
    hot_water_price: Optional[float] = None


# ==================== 辅助函数 ====================

def get_pricing() -> dict:
    settings = get_settings()
    return {
        "electricity_price": settings.ELECTRICITY_PRICE,
        "cold_water_price": settings.COLD_WATER_PRICE,
        "hot_water_price": settings.HOT_WATER_PRICE,
    }


def _empty_statistics() -> dict:
    return {
        "total_months": 0,
        "avg_electricity_usage": 0,
        "avg_electricity_cost": 0,
        "avg_cold_water_usage": 0,
        "avg_cold_water_cost": 0,
        "avg_hot_water_usage": 0,
        "avg_hot_water_cost": 0,
        "avg_total_cost": 0,
        "yearly_electricity_usage": 0,
        "yearly_cold_water_usage": 0,
        "yearly_hot_water_usage": 0,
        "yearly_total_cost": 0,
    }


def compute_monthly_breakdown(
    readings: list[MeterReading],
    target_year: int,
    prices: dict,
) -> tuple[list[dict], dict, Optional[str]]:
    """使用日均速率分配法计算月度用量。

    将每对连续读数的用量按天数均匀分配到各日历月，解决：
    - 读数不跨月时归属到错误月份的问题
    - 空月份后链条断裂的问题
    - 当前月部分数据的估算问题
    """
    months_data: list[dict] = []

    if len(readings) < 2:
        return months_data, _empty_statistics(), None

    sorted_readings = sorted(readings, key=lambda r: r.reading_date)

    # 月度累计器: {month: {'elec': float, 'cold': float, 'hot': float, 'days': int}}
    months_actual: dict[int, dict] = {m: {"elec": 0.0, "cold": 0.0, "hot": 0.0, "days": 0} for m in range(1, 13)}

    # 逐对处理连续读数，按天分配到各月
    for i in range(1, len(sorted_readings)):
        prev = sorted_readings[i - 1]
        curr = sorted_readings[i]

        days_between = (curr.reading_date - prev.reading_date).days
        if days_between <= 0:
            continue

        elec_per_day = max(0, curr.electricity_reading - prev.electricity_reading) / days_between
        cold_per_day = max(0, curr.cold_water_reading - prev.cold_water_reading) / days_between
        hot_per_day = max(0, curr.hot_water_reading - prev.hot_water_reading) / days_between

        # 将 [prev.date, curr.date) 的每一天归属到对应月份
        for d in range(days_between):
            day = prev.reading_date + timedelta(days=d)
            if day.year == target_year:
                m = day.month
                months_actual[m]["elec"] += elec_per_day
                months_actual[m]["cold"] += cold_per_day
                months_actual[m]["hot"] += hot_per_day
                months_actual[m]["days"] += 1

    # 构建月数据列表（仅包含有实际数据的月份，不做估算）
    for m in range(1, 13):
        actual = months_actual[m]

        if actual["days"] == 0:
            continue

        days_in_month = calendar.monthrange(target_year, m)[1]
        total_elec = actual["elec"]
        total_cold = actual["cold"]
        total_hot = actual["hot"]
        elec_cost = total_elec * prices["electricity_price"]
        cold_cost = total_cold * prices["cold_water_price"]
        hot_cost = total_hot * prices["hot_water_price"]

        months_data.append({
            "year": target_year,
            "month": m,
            "electricity_usage": round(total_elec, 2),
            "electricity_cost": round(elec_cost, 2),
            "cold_water_usage": round(total_cold, 2),
            "cold_water_cost": round(cold_cost, 2),
            "hot_water_usage": round(total_hot, 2),
            "hot_water_cost": round(hot_cost, 2),
            "total_cost": round(elec_cost + cold_cost + hot_cost, 2),
            "days_covered": actual["days"],
            "days_in_month": days_in_month,
            "is_estimated": False,
        })

    # 计算统计
    n = len(months_data)
    total_elec = sum(m["electricity_usage"] for m in months_data)
    total_cold = sum(m["cold_water_usage"] for m in months_data)
    total_hot = sum(m["hot_water_usage"] for m in months_data)
    total_cost = sum(m["total_cost"] for m in months_data)
    ep, cp, hp = prices["electricity_price"], prices["cold_water_price"], prices["hot_water_price"]

    statistics = {
        "total_months": n,
        "avg_electricity_usage": round(total_elec / n, 2) if n > 0 else 0,
        "avg_electricity_cost": round(total_elec * ep / n, 2) if n > 0 else 0,
        "avg_cold_water_usage": round(total_cold / n, 2) if n > 0 else 0,
        "avg_cold_water_cost": round(total_cold * cp / n, 2) if n > 0 else 0,
        "avg_hot_water_usage": round(total_hot / n, 2) if n > 0 else 0,
        "avg_hot_water_cost": round(total_hot * hp / n, 2) if n > 0 else 0,
        "avg_total_cost": round(total_cost / n, 2) if n > 0 else 0,
        "yearly_electricity_usage": round(total_elec, 2),
        "yearly_cold_water_usage": round(total_cold, 2),
        "yearly_hot_water_usage": round(total_hot, 2),
        "yearly_total_cost": round(total_cost, 2),
    }

    return months_data, statistics, None


# ==================== 路由 ====================

@router.post("/readings", response_model=MeterReadingResponse)
async def create_meter_reading(
    data: MeterReadingCreate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """添加抄表记录"""
    reading_date = datetime.strptime(data.reading_date, "%Y-%m-%d").date()

    existing = await db.execute(
        select(MeterReading).where(
            MeterReading.created_by == str(account.id),
            MeterReading.reading_date == reading_date,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"日期 {data.reading_date} 已有抄表记录，请使用更新接口")

    reading = MeterReading(
        reading_date=reading_date,
        electricity_reading=data.electricity_reading,
        cold_water_reading=data.cold_water_reading,
        hot_water_reading=data.hot_water_reading,
        notes=data.notes,
        scope=data.scope,
        shared_with=shared_with_to_json(data.shared_with) if data.scope == "shared" else None,
        created_by=str(account.id),
        group_id=account.group_id if (data.scope == "shared" and not data.shared_with) else None,
    )
    db.add(reading)
    await db.commit()
    await db.refresh(reading)
    return MeterReadingResponse.from_orm_model(reading)


@router.get("/readings", response_model=list[MeterReadingResponse])
async def list_meter_readings(
    start_date: Optional[str] = Query(None, description="开始日期 YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="结束日期 YYYY-MM-DD"),
    limit: int = Query(100, ge=1, le=500),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取抄表记录列表（同组共享 + 指定用户共享 + 个人）"""
    query = select(MeterReading)

    query = query.where(build_access_filter(MeterReading, account.id, account.group_id))

    if start_date:
        start = datetime.strptime(start_date, "%Y-%m-%d").date()
        query = query.where(MeterReading.reading_date >= start)
    if end_date:
        end = datetime.strptime(end_date, "%Y-%m-%d").date()
        query = query.where(MeterReading.reading_date <= end)

    query = query.order_by(MeterReading.reading_date.desc()).limit(limit)
    result = await db.execute(query)
    return [MeterReadingResponse.from_orm_model(r) for r in result.scalars().all()]


@router.get("/readings/{reading_id}", response_model=MeterReadingResponse)
async def get_meter_reading(
    reading_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取单条抄表记录"""
    reading = await db.get(MeterReading, reading_id)
    if not reading:
        raise HTTPException(status_code=404, detail="抄表记录不存在")

    if not can_access_item(reading, account.id, account.group_id):
        raise HTTPException(status_code=403, detail="无权查看此抄表记录")

    return MeterReadingResponse.from_orm_model(reading)


@router.put("/readings/{reading_id}", response_model=MeterReadingResponse)
async def update_meter_reading(
    reading_id: int,
    data: MeterReadingUpdate,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """更新抄表记录"""
    reading = await db.get(MeterReading, reading_id)
    if not reading:
        raise HTTPException(status_code=404, detail="抄表记录不存在")

    if not can_modify_item(reading, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权修改此抄表记录")

    if data.reading_date is not None:
        new_date = datetime.strptime(data.reading_date, "%Y-%m-%d").date()
        existing = await db.execute(
            select(MeterReading).where(
                MeterReading.created_by == str(account.id),
                MeterReading.reading_date == new_date,
                MeterReading.id != reading_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail=f"日期 {data.reading_date} 已有抄表记录")
        reading.reading_date = new_date

    if data.electricity_reading is not None:
        reading.electricity_reading = data.electricity_reading
    if data.cold_water_reading is not None:
        reading.cold_water_reading = data.cold_water_reading
    if data.hot_water_reading is not None:
        reading.hot_water_reading = data.hot_water_reading
    if data.notes is not None:
        reading.notes = data.notes
    if data.scope is not None:
        reading.scope = data.scope
        reading.group_id = account.group_id if (data.scope == "shared" and not data.shared_with) else None
    if data.shared_with is not None:
        reading.shared_with = shared_with_to_json(data.shared_with) if data.scope == "shared" else None

    reading.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(reading)
    return MeterReadingResponse.from_orm_model(reading)


@router.delete("/readings/{reading_id}")
async def delete_meter_reading(
    reading_id: int,
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """删除抄表记录"""
    reading = await db.get(MeterReading, reading_id)
    if not reading:
        raise HTTPException(status_code=404, detail="抄表记录不存在")

    if not can_modify_item(reading, account.id, account.role == "admin"):
        raise HTTPException(status_code=403, detail="无权删除此抄表记录")

    await db.delete(reading)
    await db.commit()
    return {"status": "ok", "message": "已删除抄表记录"}


@router.get("/monthly-summary", response_model=MonthlySummaryResponse)
async def get_monthly_summary(
    year: Optional[int] = Query(None, description="年份，默认当前年"),
    account: Account = Depends(get_current_account),
    db: AsyncSession = Depends(get_db),
):
    """获取月度水电汇总（用量 + 花费），用于图表可视化。

    使用日均速率分配法：将每对连续读数的用量按天数均匀分配到各日历月。
    对当前月剩余天数基于最新日均速率做估算。
    """
    target_year = year or date.today().year

    # 查询范围：前一年12月1日至目标年12月31日，确保正月有基线
    query_start = date(target_year - 1, 12, 1)
    query_end = date(target_year, 12, 31)

    query = select(MeterReading).where(
        build_access_filter(MeterReading, account.id, account.group_id)
    )

    query = query.where(
        and_(
            MeterReading.reading_date >= query_start,
            MeterReading.reading_date <= query_end,
        ),
    ).order_by(MeterReading.reading_date)

    result = await db.execute(query)
    all_readings = list(result.scalars().all())

    months_data, statistics, estimated_month = compute_monthly_breakdown(
        all_readings, target_year, get_pricing(),
    )

    return MonthlySummaryResponse(
        months=[MonthlyUsageItem(**m) for m in months_data],
        config=get_pricing(),
        statistics=MonthlyStatistics(**statistics),
        estimated_month=estimated_month,
    )


@router.get("/config")
async def get_rental_config(
    account: Account = Depends(get_current_account),
):
    """获取当前水电单价配置"""
    return get_pricing()


@router.put("/config")
async def update_rental_config(
    data: RentalConfigUpdate,
    account: Account = Depends(get_current_account),
):
    """更新水电单价配置（仅管理员可操作，注意：修改仅影响当前进程，重启后恢复为 .env 配置值）"""
    if account.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可修改单价配置")

    settings = get_settings()

    if data.electricity_price is not None:
        settings.ELECTRICITY_PRICE = data.electricity_price
    if data.cold_water_price is not None:
        settings.COLD_WATER_PRICE = data.cold_water_price
    if data.hot_water_price is not None:
        settings.HOT_WATER_PRICE = data.hot_water_price

    return get_pricing()
