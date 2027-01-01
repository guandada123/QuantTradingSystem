"""shared.trading_calendar 单元测试。

覆盖重点：
  1. naive UTC 输入必须按 UTC 解释（容器内 TZ 未设置，``datetime.now()`` 是 UTC 墙钟）；
     若被误当本地时间，判定时段会整体偏 8 小时 —— 这是本模块存在的直接原因。
  2. 已设 TZ=Asia/Shanghai 的环境（aware 输入）行为必须一致，保证将来加 TZ 不变性。
  3. 会话边界（9:15/11:35/12:55/15:35）取等号闭合。
  4. 周末全天不执行；extra_holidays 生效。
"""

from datetime import UTC, date, datetime
from datetime import time as dtime

import pytest

import shared.trading_calendar as tc
from shared.trading_calendar import (
    CN_TZ,
    holiday_calendar_stale,
    is_continuous_trading,
    is_trading_day,
    is_trading_time,
    session_label,
    should_run_now,
    to_beijing,
    trading_days_between,
    validate_trade_dates,
)


def _utc(y, m, d, h, mi=0):
    """构造 naive UTC datetime（模拟容器里 datetime.now() 的返回形态）"""
    return datetime(y, m, d, h, mi)


# ---------- to_beijing ----------


def test_naive_utc_is_interpreted_as_utc_not_local():
    """核心用例：naive 输入按 UTC 解释。

    2026-09-01 22:00 北京 = 14:00 UTC。若 naive 被当成本地时间，
    这里会得到 22:00+08:00（即北京时间 06:00 次日），判定时段整体错位。
    """
    bj = to_beijing(_utc(2026, 9, 1, 14, 0))
    assert bj.tzinfo is not None
    assert bj.hour == 22 and bj.date() == date(2026, 9, 1)


def test_naive_utc_crossing_day_boundary():
    """UTC 16:30 = 北京次日 00:30，跨日必须正确进位"""
    bj = to_beijing(_utc(2026, 9, 1, 16, 30))
    assert bj.date() == date(2026, 9, 2)
    assert bj.hour == 0 and bj.minute == 30


def test_aware_input_is_converted_not_reinterpreted():
    """aware 输入走 astimezone，不做「补 UTC」的假设"""
    sh = datetime(2026, 9, 1, 10, 0, tzinfo=CN_TZ)
    assert to_beijing(sh).hour == 10

    utc_aware = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)
    assert to_beijing(utc_aware).hour == 18


def test_default_arg_returns_aware_beijing_now():
    """不传参时必须返回 aware 北京时间，且与真实 UTC now 只差时区"""
    bj = to_beijing()
    ref = datetime.now(UTC).astimezone(CN_TZ)
    assert bj.tzinfo is not None
    assert abs((bj - ref).total_seconds()) < 5


# ---------- is_trading_day ----------


@pytest.mark.parametrize(
    "d,expected",
    [
        (date(2026, 8, 31), True),  # 周一
        (date(2026, 9, 1), True),  # 周二
        (date(2026, 9, 4), True),  # 周五
        (date(2026, 8, 29), False),  # 周六
        (date(2026, 8, 30), False),  # 周日
    ],
)
def test_is_trading_day_weekday_logic(d, expected):
    assert is_trading_day(d) is expected


def test_extra_holidays_skips_weekday():
    """extra_holidays 与内置表取并集（显式注入依然有效）。"""
    hol = frozenset({date(2026, 10, 12)})  # 2026-10-12 是普通周一，不在内置休市表
    assert is_trading_day(date(2026, 10, 12)) is True
    assert is_trading_day(date(2026, 10, 12), hol) is False
    assert is_trading_day(date(2026, 10, 13), hol) is True  # 未列出的周二仍是交易日


# ---------- 内置休市表（2026-10-11 审计 P1-9 整改） ----------


@pytest.mark.parametrize(
    "d",
    [date(2026, 1, 2), date(2026, 5, 4), date(2026, 10, 1), date(2026, 10, 5)],
)
def test_builtin_holidays_apply_within_coverage_year(d):
    """覆盖年份（2026）内的休市日 → False（修复前会误判为交易日）。"""
    assert is_trading_day(d) is False
    assert holiday_calendar_stale(d) is False


def test_uncovered_year_falls_back_to_weekday_only():
    """覆盖年份之外 → **fail-open**（宁可多跑，不可漏跑）：按周一至周五判定。

    这是模块 docstring 记录的既有取舍，加休市表不得破坏它。
    """
    d = date(2028, 10, 2)  # 2028-10-02 周一（表只覆盖到 2027，未覆盖 2028）
    assert is_trading_day(d) is True, "年份未覆盖时必须回退 weekday-only，不得误判休市"
    assert holiday_calendar_stale(d) is True, "应能显式暴露「表未覆盖」"


@pytest.mark.parametrize(
    "d,expected",
    [
        (date(2027, 1, 1), False),  # 2027 元旦（周五）休市
        (date(2027, 1, 2), False),  # 周六
        (date(2027, 1, 4), True),  # 2027-01-04 周一 恢复交易
        (date(2027, 2, 8), False),  # 2027 春节
        (date(2027, 10, 1), False),  # 2027 国庆（周五）
    ],
)
def test_builtin_holidays_cover_2027_as_well(d, expected):
    """2027-01-02 起休市表扩到 2026-2027（year 为区间字符串），2027 节假日必须生效。"""
    assert is_trading_day(d) is expected
    assert holiday_calendar_stale(d) is False


def test_use_builtin_holidays_can_be_disabled():
    """逃生舱：显式关闭内置表（供特殊场景），行为回到纯 weekday。"""
    assert is_trading_day(date(2026, 10, 1), use_builtin_holidays=False) is True


def test_holidays_file_fail_open_when_missing(monkeypatch, tmp_path):
    """休市表缺失/损坏 → 空集 + 年份 None（fail-open），且 stale 为真。"""
    monkeypatch.setattr(tc, "HOLIDAYS_PATH", tmp_path / "nope.json")
    tc.clear_holidays_cache()
    try:
        assert is_trading_day(date(2026, 10, 1)) is True  # 读不到 → 不误判休市
        assert holiday_calendar_stale(date(2026, 10, 1)) is True
    finally:
        tc.clear_holidays_cache()


# ---------- is_trading_time ----------


@pytest.mark.parametrize(
    "utc_dt,expected,label",
    [
        (_utc(2026, 9, 1, 1, 15), True, "北京09:15 早盘开盘"),
        (_utc(2026, 9, 1, 1, 0), False, "北京09:00 盘前"),
        (_utc(2026, 9, 1, 2, 0), True, "北京10:00 早盘中"),
        (_utc(2026, 9, 1, 3, 35), True, "北京11:35 早盘收尾边界"),
        (_utc(2026, 9, 1, 3, 40), False, "北京11:40 午休"),
        (_utc(2026, 9, 1, 4, 55), True, "北京12:55 午盘开盘边界"),
        (_utc(2026, 9, 1, 4, 50), False, "北京12:50 午休"),
        (_utc(2026, 9, 1, 6, 0), True, "北京14:00 午盘中"),
        (_utc(2026, 9, 1, 7, 35), True, "北京15:35 收盘后收尾边界"),
        (_utc(2026, 9, 1, 7, 40), False, "北京15:40 已收市"),
        (_utc(2026, 9, 1, 14, 0), False, "北京22:00 夜间"),
        (_utc(2026, 9, 1, 0, 0), False, "北京08:00 清晨"),
        (_utc(2026, 9, 1, 23, 0), False, "北京次日07:00 跨日"),
    ],
)
def test_is_trading_time_session_windows(utc_dt, expected, label):
    assert is_trading_time(utc_dt) is expected, label


def test_overnight_utc_maps_to_next_beijing_day():
    """UTC 16:00 = 北京次日 00:00 → 非交易时段（不是当天 16:00）"""
    assert is_trading_time(_utc(2026, 9, 1, 16, 0)) is False
    # UTC 23:00 = 北京 07:00 → 仍非交易时段
    assert is_trading_time(_utc(2026, 9, 1, 23, 0)) is False


def test_weekend_never_trading_time_even_at_10am():
    """周六北京 10:00 处于早盘时段，但周末必须跳过"""
    # UTC 2026-08-29(六) 02:00 = 北京 08-29 10:00
    assert is_trading_time(_utc(2026, 8, 29, 2, 0)) is False
    # 周日同理
    assert is_trading_time(_utc(2026, 8, 30, 2, 0)) is False


def test_grace_minutes_extends_windows():
    """grace_minutes 双向放宽边界"""
    # 北京 09:16 本就在时段内
    assert is_trading_time(_utc(2026, 9, 1, 1, 16)) is True
    # 北京 09:10 默认不在；放宽 10 分钟后进入
    assert is_trading_time(_utc(2026, 9, 1, 1, 10)) is False
    assert is_trading_time(_utc(2026, 9, 1, 1, 10), grace_minutes=10) is True
    # 收盘侧同样放宽
    assert is_trading_time(_utc(2026, 9, 1, 7, 40)) is False
    assert is_trading_time(_utc(2026, 9, 1, 7, 40), grace_minutes=10) is True


def test_extra_holidays_blocks_trading_time():
    """节假日：即使工作日盘中时段也必须跳过（内置表 + 显式注入两条路径）"""
    # 内置表：2026-10-01（周四，国庆）现在直接判非交易日（修复前此处为 True）
    assert is_trading_time(_utc(2026, 10, 1, 2, 0)) is False
    # 显式注入：普通周一盘中正常，注入 extra_holidays 后拦下
    hol = frozenset({date(2026, 10, 12)})  # 2026-10-12 是普通周一
    assert is_trading_time(_utc(2026, 10, 12, 2, 0)) is True
    assert is_trading_time(_utc(2026, 10, 12, 2, 0), extra_holidays=hol) is False


# ---------- should_run_now ----------


def test_should_run_now_matches_is_trading_time():
    assert should_run_now() == is_trading_time()


def test_accepts_aware_input_identically():
    """aware 与等价 naive-UTC 输入必须给出相同判定（TZ 无关性）"""
    naive_utc = _utc(2026, 9, 1, 2, 0)  # 北京 10:00 周二
    aware_utc = naive_utc.replace(tzinfo=UTC)
    assert is_trading_time(naive_utc) is is_trading_time(aware_utc) is True


def test_session_constants_sane():
    """会话边界常量自身合理性（防手滑写反）"""
    from shared.trading_calendar import SESSIONS

    assert len(SESSIONS) == 2
    for start, end in SESSIONS:
        assert isinstance(start, dtime) and isinstance(end, dtime)
        assert start < end
    # 两个会话不重叠
    assert SESSIONS[0][1] < SESSIONS[1][0]


# ---------- 4-6：严格交易时段（含午休） ----------


@pytest.mark.parametrize(
    "utc_dt,expected_label,expected_trading",
    [
        (_utc(2026, 9, 1, 1, 15), "call_auction", False),  # 北京 09:15 集合竞价
        (_utc(2026, 9, 1, 1, 25), "call_auction", False),  # 北京 09:25
        (_utc(2026, 9, 1, 1, 29), "closed", False),  # 北京 09:29 竞价后空档
        (_utc(2026, 9, 1, 1, 30), "morning", True),  # 北京 09:30 开盘
        (_utc(2026, 9, 1, 3, 30), "morning", True),  # 北京 11:30 上午收盘
        (_utc(2026, 9, 1, 3, 31), "lunch_break", False),  # 北京 11:31 午休
        (_utc(2026, 9, 1, 4, 0), "lunch_break", False),  # 北京 12:00 午休
        (_utc(2026, 9, 1, 4, 59), "lunch_break", False),  # 北京 12:59 午休
        (_utc(2026, 9, 1, 5, 0), "afternoon", True),  # 北京 13:00 下午开盘
        (_utc(2026, 9, 1, 7, 0), "afternoon", True),  # 北京 15:00 收盘
        (_utc(2026, 9, 1, 7, 1), "closed", False),  # 北京 15:01 收盘后
    ],
)
def test_session_label_and_continuous_trading_boundaries(utc_dt, expected_label, expected_trading):
    assert session_label(utc_dt) == expected_label
    assert is_continuous_trading(utc_dt) is expected_trading


def test_weekend_and_holiday_are_never_trading_time():
    sat = _utc(2026, 8, 29, 2, 0)  # 北京周六 10:00
    holiday = _utc(2026, 10, 1, 2, 0)  # 北京国庆 10:00
    for dt in (sat, holiday):
        assert session_label(dt) == "closed"
        assert is_continuous_trading(dt) is False
        assert is_trading_time(dt) is False


def test_trading_days_between_excludes_weekends_and_national_day_holidays():
    days = trading_days_between(date(2026, 9, 25), date(2026, 10, 12))
    assert [d.isoformat() for d in days] == [
        "2026-09-28",
        "2026-09-29",
        "2026-09-30",
        "2026-10-08",
        "2026-10-09",
        "2026-10-12",
    ]
    assert trading_days_between(date(2026, 9, 30), date(2026, 9, 25)) == []


# ---------- 4-6：交易日序列缺口校验（不误报） ----------


def test_validate_trade_dates_reports_only_real_missing_trading_days():
    result = validate_trade_dates(
        ["2026-09-28", "2026-09-30", "2026-10-08", "2026-10-09"],
        start_date=date(2026, 9, 25),
        end_date=date(2026, 10, 9),
    )
    # 9/26-27 周末、10/1-10/7 国庆休市均不进入缺口，只有缺 9/29 周二
    assert result["missing_trading_days"] == ["2026-09-29"]
    assert result["non_trading_dates"] == []
    assert result["calendar_stale"] is False
    assert result["unique_count"] == 4
    assert result["is_sorted_ascending"] is True


def test_validate_trade_dates_flags_weekend_holiday_input_without_false_gap():
    result = validate_trade_dates(
        ["2026-08-29", "2026-09-28", "2026-10-01", "2026-10-08"],
        start_date=date(2026, 9, 28),
        end_date=date(2026, 10, 9),
    )
    assert result["non_trading_dates"] == ["2026-08-29", "2026-10-01"]
    # 周末与国庆整段均不算缺口；完整交易日内只缺 9/29、9/30、10/9
    assert result["missing_trading_days"] == ["2026-09-29", "2026-09-30", "2026-10-09"]


def test_validate_trade_dates_ignore_dates_covers_suspension():
    result = validate_trade_dates(
        ["2026-09-28", "2026-09-30"],
        start_date=date(2026, 9, 28),
        end_date=date(2026, 9, 30),
        ignore_dates=["2026-09-29"],
    )
    assert result["missing_trading_days"] == []
    assert result["non_trading_dates"] == []


def test_validate_trade_dates_extra_holidays_applies():
    result = validate_trade_dates(
        ["2026-09-28", "2026-09-30"],
        start_date=date(2026, 9, 28),
        end_date=date(2026, 9, 30),
        extra_holidays=frozenset({date(2026, 9, 29)}),
    )
    assert result["missing_trading_days"] == []


def test_validate_trade_dates_duplicates_sorting_and_coercion():
    result = validate_trade_dates(
        [datetime(2026, 9, 30, 15, 0), "2026-09-28", "20260930", "2026-09-29"]
    )
    assert result["input_count"] == 4
    assert result["unique_count"] == 3
    assert result["duplicates"] == ["2026-09-30"]
    assert result["is_sorted_ascending"] is False
    assert result["first_date"] == "2026-09-28"
    assert result["last_date"] == "2026-09-30"


def test_validate_trade_dates_explicit_range_extends_missing():
    result = validate_trade_dates(
        ["2026-09-28"],
        start_date=date(2026, 9, 28),
        end_date=date(2026, 9, 30),
    )
    assert result["missing_trading_days"] == ["2026-09-29", "2026-09-30"]


def test_validate_trade_dates_uncovered_year_marks_stale_instead_of_silent():
    result = validate_trade_dates(
        ["2028-10-02"],
        start_date=date(2028, 10, 2),
        end_date=date(2028, 10, 6),
    )
    assert result["calendar_stale"] is True
    # 无 2028 休市表时仅按工作日近似，调用方应传 extra_holidays 或视为未验证
    assert result["missing_trading_days"] == [
        "2028-10-03",
        "2028-10-04",
        "2028-10-05",
        "2028-10-06",
    ]


def test_validate_trade_dates_empty_input():
    result = validate_trade_dates([], start_date=date(2026, 9, 28), end_date=date(2026, 9, 30))
    assert result["first_date"] is None
    assert result["missing_trading_days"] == ["2026-09-28", "2026-09-29", "2026-09-30"]
    empty = validate_trade_dates([])
    assert empty["missing_trading_days"] == []
    assert empty["calendar_stale"] is False
