"""农历/公历纪念日倒计时测试。

倒计时规则需要与前端 ``frontend/src/lib/lunar-utils.ts`` 保持一致：
- 每年重复取下一个同名农历月日；
- 闰月纪念日在没有闰月的年份按同名平月计算；
- 每月重复依次经过每个农历月（含闰月），日号超出当月天数时取月末。
"""
from datetime import date

from backend.app.utils.lunar import (
    anniversary_countdown,
    lunar_date_info,
    lunar_to_solar,
)


def test_lunar_yearly_uses_next_lunar_occurrence():
    """今天（2026-12-05）在农历八月十五之后，下一次是 2027-09-15。"""
    cd = anniversary_countdown(
        date(2020, 10, 1), "lunar", "yearly", date(2026, 12, 5)
    )
    assert cd.next_date == date(2027, 9, 15)
    assert cd.days == 284
    assert cd.label == "还有284天"
    assert cd.lunar_label == "八月十五"
    assert cd.leap_fallback is False


def test_lunar_yearly_today_is_zero():
    cd = anniversary_countdown(
        date(2020, 10, 1), "lunar", "yearly", date(2026, 9, 25)
    )
    assert cd.days == 0
    assert cd.label == "就是今天"
    assert cd.next_date == date(2026, 9, 25)


def test_lunar_monthly_rolls_across_lunar_month():
    """农历八月十五（每月重复）在十月廿七之后，下一次是十一月十五。"""
    cd = anniversary_countdown(
        date(2020, 10, 1), "lunar", "monthly", date(2026, 12, 5)
    )
    assert cd.next_date == date(2026, 12, 23)
    assert cd.days == 18
    assert cd.lunar_label == "冬月十五"


def test_lunar_leap_month_falls_back_to_regular_month():
    """2025-07-25 是闰六月初一；2026/2027 没有闰六月，按六月初一计算。"""
    cd = anniversary_countdown(
        date(2025, 7, 25), "lunar", "yearly", date(2026, 12, 5)
    )
    assert cd.next_date == date(2027, 7, 4)
    assert cd.days == 211
    assert cd.lunar_label == "六月初一"
    assert cd.leap_fallback is True


def test_lunar_leap_month_used_when_available():
    cd = anniversary_countdown(
        date(2025, 7, 25), "lunar", "yearly", date(2025, 7, 1)
    )
    assert cd.next_date == date(2025, 7, 25)
    assert cd.days == 24
    assert cd.lunar_label == "闰六月初一"
    assert cd.leap_fallback is False


def test_lunar_monthly_clamps_day_30_to_month_end():
    """2020-10-16 是八月三十；2026 年农历八月只有 29 天，取八月廿九。"""
    cd = anniversary_countdown(
        date(2020, 10, 16), "lunar", "monthly", date(2026, 9, 20)
    )
    assert cd.next_date == date(2026, 10, 9)
    assert cd.lunar_label == "八月廿九"


def test_lunar_none_keeps_stored_solar_date():
    cd = anniversary_countdown(
        date(2020, 10, 1), "lunar", "none", date(2026, 12, 5)
    )
    assert cd.days == -2256
    assert cd.label == "已过2256天"
    assert cd.next_date == date(2020, 10, 1)
    assert cd.lunar_label == "八月十五"


def test_lunar_to_solar_leap_fallback():
    solar, actual, fallback = lunar_to_solar(2026, -6, 1)
    assert solar == date(2026, 7, 14)
    assert actual.year == 2026
    assert actual.month == 6
    assert actual.day == 1
    assert fallback is True


def test_lunar_to_solar_clamps_month_end():
    """2026 年农历八月只有 29 天，选三十时落到廿九。"""
    solar, actual, fallback = lunar_to_solar(2026, 8, 30)
    assert solar == date(2026, 10, 9)
    assert actual.month == 8
    assert actual.day == 29
    assert fallback is False


def test_solar_yearly_feb_29_falls_back_to_28():
    cd = anniversary_countdown(
        date(2020, 2, 29), "solar", "yearly", date(2027, 1, 1)
    )
    assert cd.next_date == date(2027, 2, 28)
    assert cd.days == 58
    assert cd.lunar_label is None


def test_solar_monthly_clamps_day_31():
    cd = anniversary_countdown(
        date(2026, 1, 31), "solar", "monthly", date(2027, 2, 1)
    )
    assert cd.next_date == date(2027, 2, 28)
    assert cd.days == 27


def test_lunar_date_info_marks_leap_month():
    info = lunar_date_info(date(2025, 7, 25))
    assert info.is_leap is True
    assert info.month == -6
    assert info.label == "闰六月初一"
