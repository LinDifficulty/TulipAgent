"""农历换算与纪念日倒计时。

约定：数据库里的纪念日 ``date`` 始终存公历日期。农历纪念日存的是用户选中
的农历日期在锚定年份对应的公历日期，农历月日由该日期反推（闰月为负数，
例如 -6 表示闰六月）。

前端用 lunar-javascript，后端用同作者的 lunar-python，两者的历法数据一致。
倒计时规则两端保持一致：

- 每年重复：取下一个同名农历月日；闰月纪念日在没有闰月的年份按同名平月计算。
- 每月重复：依次经过每个农历月（含闰月）；日号超出当月天数时取当月最后一天。
- 不重复：只按存储的公历日期计算，已过则返回负数天数。
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date

from lunar_python import Lunar, LunarMonth, Solar

LUNAR_MONTH_NAMES = (
    "",
    "正月", "二月", "三月", "四月", "五月", "六月",
    "七月", "八月", "九月", "十月", "冬月", "腊月",
)

LUNAR_DAY_NAMES = (
    "",
    "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
    "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
    "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
)


@dataclass(frozen=True)
class LunarDateInfo:
    """一个农历日期。month 为负数表示闰月。"""

    year: int
    month: int
    day: int

    @property
    def is_leap(self) -> bool:
        return self.month < 0

    @property
    def label(self) -> str:
        return lunar_month_day_label(self.month, self.day)


@dataclass(frozen=True)
class Countdown:
    """纪念日倒计时结果。"""

    days: int
    label: str
    next_date: date
    # 农历纪念日：下次发生日期对应的农历文案（闰月年份会显示「闰X月」）
    lunar_label: str | None = None
    # 闰月纪念日遇到没有闰月的年份，按同名平月计算
    leap_fallback: bool = False


def lunar_month_day_label(month: int, day: int) -> str:
    """农历月日文案，如 八月十五 / 闰六月初一。"""
    prefix = "闰" if month < 0 else ""
    abs_month = abs(month)
    month_name = (
        LUNAR_MONTH_NAMES[abs_month]
        if 1 <= abs_month <= 12
        else f"{abs_month}月"
    )
    day_name = LUNAR_DAY_NAMES[day] if 1 <= day <= 30 else f"{day}日"
    return f"{prefix}{month_name}{day_name}"


def _lunar_month_info(year: int, month: int) -> LunarMonth | None:
    """取农历月信息；年份/月份不存在时返回 None（lunar-python 对不存在的闰月返回 None）。"""
    try:
        return LunarMonth.fromYm(year, month)
    except Exception:
        return None


def lunar_date_info(value: date) -> LunarDateInfo:
    """公历日期 -> 农历日期。"""
    lunar = Solar.fromYmd(value.year, value.month, value.day).getLunar()
    return LunarDateInfo(year=lunar.getYear(), month=lunar.getMonth(), day=lunar.getDay())


def lunar_to_solar(
    lunar_year: int,
    month: int,
    day: int,
) -> tuple[date, LunarDateInfo, bool]:
    """农历年月日 -> 公历日期。

    ``month`` 为负数表示闰月；目标年份没有该闰月时回退到同名平月。
    日号超过当月天数时取当月最后一天（与前端规则一致）。

    Returns:
        (公历日期, 实际使用的农历日期, 是否发生了闰月回退)
    """
    fallback = False
    target_month = month
    if target_month < 0 and _lunar_month_info(lunar_year, target_month) is None:
        target_month = -target_month
        fallback = True

    info = _lunar_month_info(lunar_year, target_month)
    if info is None:
        raise ValueError(f"无效的农历日期：{lunar_year}-{month}-{day}")

    actual_day = min(day, info.getDayCount())
    solar = Lunar.fromYmd(lunar_year, target_month, actual_day).getSolar()
    return (
        date(solar.getYear(), solar.getMonth(), solar.getDay()),
        LunarDateInfo(year=lunar_year, month=target_month, day=actual_day),
        fallback,
    )


def next_lunar_month(year: int, month: int) -> tuple[int, int]:
    """下一个农历月（含闰月）。month 为负数表示闰月。"""
    if month < 0:
        regular = -month
        return (year + 1, 1) if regular == 12 else (year, regular + 1)

    if _lunar_month_info(year, -month) is not None:
        return year, -month
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _days_label(days: int) -> str:
    if days == 0:
        return "就是今天"
    if days > 0:
        return f"还有{days}天"
    return f"已过{-days}天"


def _yearly_solar_date(stored_date: date, year: int) -> date:
    """公历每年重复：2 月 29 日在平年落到 2 月 28 日。"""
    try:
        return stored_date.replace(year=year)
    except ValueError:
        return stored_date.replace(year=year, day=28)


def _solar_repeat_countdown(
    stored_date: date,
    repeat_rule: str,
    today: date,
) -> Countdown:
    if repeat_rule == "monthly":
        def month_day(year: int, month: int) -> date:
            last_day = calendar.monthrange(year, month)[1]
            return date(year, month, min(stored_date.day, last_day))

        target = month_day(today.year, today.month)
        if target < today:
            target = (
                month_day(today.year + 1, 1)
                if today.month == 12
                else month_day(today.year, today.month + 1)
            )
    else:
        target = _yearly_solar_date(stored_date, today.year)
        if target < today:
            target = _yearly_solar_date(stored_date, today.year + 1)

    days = (target - today).days
    return Countdown(days=days, label=_days_label(days), next_date=target)


def _lunar_repeat_countdown(
    source_lunar: LunarDateInfo,
    repeat_rule: str,
    today: date,
) -> Countdown:
    today_lunar = lunar_date_info(today)

    if repeat_rule == "monthly":
        target, actual, fallback = lunar_to_solar(
            today_lunar.year, today_lunar.month, source_lunar.day
        )
        if target < today:
            year, month = next_lunar_month(today_lunar.year, today_lunar.month)
            target, actual, fallback = lunar_to_solar(year, month, source_lunar.day)
    else:
        target, actual, fallback = lunar_to_solar(
            today_lunar.year, source_lunar.month, source_lunar.day
        )
        if target < today:
            target, actual, fallback = lunar_to_solar(
                today_lunar.year + 1, source_lunar.month, source_lunar.day
            )

    days = (target - today).days
    return Countdown(
        days=days,
        label=_days_label(days),
        next_date=target,
        lunar_label=actual.label,
        leap_fallback=fallback,
    )


def anniversary_countdown(
    stored_date: date,
    calendar_type: str = "solar",
    repeat_rule: str = "yearly",
    today: date | None = None,
) -> Countdown:
    """计算纪念日距下次发生还有多少天。

    Args:
        stored_date: 数据库中的公历日期。
        calendar_type: ``solar`` 公历 / ``lunar`` 农历。
        repeat_rule: ``yearly`` 每年 / ``monthly`` 每月 / ``none`` 不重复。
        today: 参照日期，默认今天（便于测试注入）。
    """
    today = today or date.today()

    if repeat_rule == "none":
        days = (stored_date - today).days
        lunar_label = (
            lunar_date_info(stored_date).label
            if calendar_type == "lunar"
            else None
        )
        return Countdown(
            days=days,
            label=_days_label(days),
            next_date=stored_date,
            lunar_label=lunar_label,
        )

    if calendar_type == "lunar":
        return _lunar_repeat_countdown(
            lunar_date_info(stored_date), repeat_rule, today
        )

    return _solar_repeat_countdown(stored_date, repeat_rule, today)
