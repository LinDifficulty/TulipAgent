"""租房水电业务计算 — 与路由层解耦，供 router 和 agent 工具共用"""
import calendar
from datetime import timedelta
from typing import Optional

from ..models.rental import MeterReading


def empty_statistics() -> dict:
    """空统计结果"""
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
        return months_data, empty_statistics(), None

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
