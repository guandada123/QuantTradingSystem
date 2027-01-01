"""A股交易时段判定 — 定时任务调度守卫的单一真源。

背景（2026-09-01 run#59 定位）：
    QTS 容器内 TZ 未设置，进程时钟为 UTC；而 APScheduler 的 trigger 硬编码
    ``timezone="Asia/Shanghai"``。二者不一致导致：
      · cron ``hour=15`` 触发在北京 15:00，但函数体内 ``datetime.now()`` 是 UTC；
      · 若直接用 ``datetime.now().hour`` 判断交易时段，会**整体偏移 8 小时**。

    因此本模块一律以「aware datetime + 显式转北京时间」实现，
    不依赖进程本地时区 —— 将来若给容器加上 TZ=Asia/Shanghai，本模块行为不变。

用法（定时任务开头守卫）::

    from shared.trading_calendar import should_run_now

    async def market_snapshot():
        if not should_run_now():
            logger.info("[定时任务] 非交易时段，跳过", job="大盘快照")
            return
        ...

设计取舍：
    **依然不硬编码猜测值**。A股节假日每年由交易所另行公布；一旦误把交易日当休市，
    会导致定时任务漏跑 → 当日数据缺失。「多跑几次无效任务」的代价远小于「漏跑一次」。
    因此（2026-10-11 审计 P1-9 整改后的口径）：
      · 休市表来自 ``shared/astock_holidays.json``（由用户既有权威源同步，带 year 标记，支持 "2026-2027" 多年份）；
      · **只在「查询年份 ∈ 文件覆盖年份」时应用**；年份不覆盖（如次年安排未公布）
        → 本文件失效，回退到「周一至周五」判定（fail-open，宁可多跑）；
      · 仍支持 ``extra_holidays`` 显式注入（可接 akshare ``tool_trade_date_hist_sina``）。
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

__all__ = [
    "CALL_AUCTION_SESSION",
    "CN_TZ",
    "MARKET_SESSIONS",
    "SESSIONS",
    "holiday_calendar_stale",
    "is_continuous_trading",
    "is_trading_day",
    "is_trading_time",
    "session_label",
    "should_run_now",
    "to_beijing",
    "trading_days_between",
    "validate_trade_dates",
]

#: 北京时间时区
CN_TZ = ZoneInfo("Asia/Shanghai")

#: 休市表（覆盖年份内生效；来源见文件内 note 字段）
HOLIDAYS_PATH = Path(__file__).resolve().parent / "astock_holidays.json"

_holidays_cache: tuple[frozenset[date], frozenset[int] | None] | None = None


def _parse_covered_years(raw: object) -> frozenset[int] | None:
    """解析 year 字段 → 覆盖年份集合；无法解析返回 None（fail-open）。

    支持：整数 2026 / 字符串 "2026" / 区间字符串 "2026-2027"（闭区间）。
    2027-01-02：权威源改为 "2026-2027" 多年份覆盖后同步到 QTS（原实现 int("2026-2027")
    会抛 ValueError 被吞成 fail-open，等于整表作废）。
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return frozenset({raw})
    text = str(raw).strip()
    if not text:
        return None
    try:
        if "-" in text:
            start_s, end_s = text.split("-", 1)
            start, end = int(start_s), int(end_s)
            if end < start:
                return None
            return frozenset(range(start, end + 1))
        return frozenset({int(text)})
    except ValueError:
        return None


def _load_holidays() -> tuple[frozenset[date], frozenset[int] | None]:
    """读取休市表 → (日期集合, 覆盖年份集合)。缺失/损坏/年份不可解析一律 fail-open（空集 + None）。"""
    global _holidays_cache  # noqa: PLW0603 - 进程内单次缓存，避免每次判定读盘
    if _holidays_cache is not None:
        return _holidays_cache
    try:
        data = json.loads(HOLIDAYS_PATH.read_text(encoding="utf-8"))
        years = _parse_covered_years(data.get("year"))
        if years is None:
            _holidays_cache = (frozenset(), None)
            return _holidays_cache
        days = frozenset(date.fromisoformat(s) for s in (data.get("all_holiday_dates") or []))
        _holidays_cache = (days, years)
    except (OSError, ValueError, KeyError, TypeError):
        # 读不到 ≠ 全是交易日：此处 fail-open，由 holiday_calendar_stale() 暴露问题
        _holidays_cache = (frozenset(), None)
    return _holidays_cache


def clear_holidays_cache() -> None:
    """清缓存（测试/热更新用）。"""
    global _holidays_cache  # noqa: PLW0603
    _holidays_cache = None


def holiday_calendar_stale(day: date | None = None) -> bool:
    """休市表是否**不覆盖**给定日期所在年 —— 为真时 is_trading_day 不应用节假日（fail-open）。

    调用方（巡检/数据质量）应据此告警：此时会「多跑」，但不会「漏跑」。
    """
    if day is None:
        day = to_beijing().date()
    _, years = _load_holidays()
    return years is None or day.year not in years


#: A股交易时段（北京时间）。开盘前后各留数分钟缓冲，
#: 尾盘放宽到 15:35 以便收盘后仍能采到一次收尾快照。
SESSIONS: tuple[tuple[dtime, dtime], ...] = (
    (dtime(9, 15), dtime(11, 35)),  # 早盘（含集合竞价）
    (dtime(12, 55), dtime(15, 35)),  # 午盘（含收盘后收尾）
)


#: 交易所严格连续竞价时段（不含集合竞价；午休 11:30-13:00 不交易）。
#: 与上面的 SESSIONS 区别：SESSIONS 给定时任务留了前后缓冲（9:15–11:35 / 12:55–15:35），
#: 本常量用于日历/数据校验，不做调度缓冲放宽。
MARKET_SESSIONS: tuple[tuple[dtime, dtime], ...] = (
    (dtime(9, 30), dtime(11, 30)),
    (dtime(13, 0), dtime(15, 0)),
)

#: 开盘集合竞价时段（沪深）
CALL_AUCTION_SESSION: tuple[dtime, dtime] = (dtime(9, 15), dtime(9, 25))


def to_beijing(dt: datetime | None = None) -> datetime:
    """把任意 datetime 转成「北京时间 aware datetime」。

    naive 输入按 **UTC** 解释 —— 这是当前容器的既有约定
    （``datetime.now()`` 返回的是 UTC 墙钟）。若容器内 TZ 已改为
    Asia/Shanghai，请改传 aware datetime，不要用 naive。
    """
    if dt is None:
        # 显式取 UTC now，避免继承进程本地时区导致语义漂移
        dt = datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(CN_TZ)


def is_trading_day(
    day: date | None = None,
    extra_holidays: frozenset[date] | set[date] | None = None,
    *,
    use_builtin_holidays: bool = True,
) -> bool:
    """是否为A股交易日（周一至周五，且不在休市表中）。

    Args:
        day: 待判日期，默认当前北京时间日期。
        extra_holidays: 额外休市日（法定节假日等），与内置表取并集。
        use_builtin_holidays: 是否应用 ``astock_holidays.json``。默认应用，
            **但仅在其覆盖年份 == day 所在年份时生效**（见模块 docstring 的 fail-open 取舍）。
    """
    if day is None:
        day = to_beijing().date()
    if day.weekday() >= 5:  # 5=周六 6=周日
        return False
    if extra_holidays and day in extra_holidays:
        return False
    if use_builtin_holidays:
        holidays, years = _load_holidays()
        # 年份不匹配 → 不应用内置表（宁可多跑，不可漏跑）
        if years is not None and day.year in years and day in holidays:
            return False
    return True


def is_trading_time(
    dt: datetime | None = None,
    extra_holidays: frozenset[date] | set[date] | None = None,
    grace_minutes: int = 0,
) -> bool:
    """当前是否处于A股交易时段。

    Args:
        dt: 待判时刻，默认当前时间（naive 按 UTC 解释）。
        extra_holidays: 额外休市日（法定节假日等）。
        grace_minutes: 时段两端放宽分钟数，用于容忍调度抖动。
    """
    bj = to_beijing(dt)
    if not is_trading_day(bj.date(), extra_holidays):
        return False
    t = bj.time()
    pad = timedelta(minutes=max(0, grace_minutes))
    for start, end in SESSIONS:
        # 用 timedelta 计算以支持跨时段放宽
        start_dt = datetime.combine(bj.date(), start) - pad
        end_dt = datetime.combine(bj.date(), end) + pad
        if start_dt.time() <= t <= end_dt.time():
            return True
    return False


def should_run_now(
    extra_holidays: frozenset[date] | set[date] | None = None,
    grace_minutes: int = 0,
) -> bool:
    """定时任务守卫：当前是否值得执行盘中任务。等价于 :func:`is_trading_time`。"""
    return is_trading_time(extra_holidays=extra_holidays, grace_minutes=grace_minutes)


def is_continuous_trading(
    dt: datetime | None = None,
    extra_holidays: frozenset[date] | set[date] | None = None,
) -> bool:
    """当前是否处于交易所严格连续竞价时段（09:30-11:30 / 13:00-15:00，午休不算）。"""
    bj = to_beijing(dt)
    if not is_trading_day(bj.date(), extra_holidays):
        return False
    t = bj.time()
    return any(start <= t <= end for start, end in MARKET_SESSIONS)


def session_label(
    dt: datetime | None = None,
    extra_holidays: frozenset[date] | set[date] | None = None,
) -> str:
    """返回时刻所属交易阶段标签。

    非交易日（周末/休市）统一返回 ``closed``；交易日内按北京时间分为：
    ``call_auction``（09:15-09:25）、``morning``（09:30-11:30）、
    ``lunch_break``（11:30-13:00，不含两端）、``afternoon``（13:00-15:00）、
    其余为 ``closed``。
    """
    bj = to_beijing(dt)
    if not is_trading_day(bj.date(), extra_holidays):
        return "closed"
    t = bj.time()
    if CALL_AUCTION_SESSION[0] <= t <= CALL_AUCTION_SESSION[1]:
        return "call_auction"
    if MARKET_SESSIONS[0][0] <= t <= MARKET_SESSIONS[0][1]:
        return "morning"
    if MARKET_SESSIONS[0][1] < t < MARKET_SESSIONS[1][0]:
        return "lunch_break"
    if MARKET_SESSIONS[1][0] <= t <= MARKET_SESSIONS[1][1]:
        return "afternoon"
    return "closed"


def _coerce_trade_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return datetime.strptime(text, "%Y%m%d").date()
    return date.fromisoformat(text[:10])


def trading_days_between(
    start_date: date,
    end_date: date,
    *,
    extra_holidays: frozenset[date] | set[date] | None = None,
    use_builtin_holidays: bool = True,
) -> list[date]:
    """返回 [start_date, end_date] 内按交易日历判定的全部交易日（含两端）。"""
    if end_date < start_date:
        return []
    days: list[date] = []
    cursor = start_date
    while cursor <= end_date:
        if is_trading_day(
            cursor,
            extra_holidays=extra_holidays,
            use_builtin_holidays=use_builtin_holidays,
        ):
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def validate_trade_dates(
    trade_dates: Iterable[date | datetime | str],
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    extra_holidays: frozenset[date] | set[date] | None = None,
    ignore_dates: Iterable[date | datetime | str] | None = None,
    use_builtin_holidays: bool = True,
) -> dict:
    """校验日线交易日序列（4-6）：周末/午休/节假日/已知停牌不误报为缺口。

    规则：
      · 非交易日（周末 + 内置休市表 + ``extra_holidays``）列入 ``non_trading_dates``；
      · ``missing_trading_days`` 只包含区间内「应为交易日、但输入缺失」的日期；
        周末、休市日、``ignore_dates``（如停牌/数据源已知缺口）都不会被算进去；
      · 区间默认取输入最小/最大日期，也可显式传 ``start_date``/``end_date``；
      · 内置休市表只覆盖 2026 年：区间跨到未覆盖年份时 ``calendar_stale=True``，
        此时缺口判定仅按工作日近似，调用方应传 ``extra_holidays``（如交易所日历）
        或将该结果视为「未验证」，避免把未知年份的法定假日误报成数据缺口。
    """
    raw_dates = list(trade_dates)
    coerced = [_coerce_trade_date(v) for v in raw_dates]
    counts: dict[date, int] = {}
    for day in coerced:
        counts[day] = counts.get(day, 0) + 1
    ordered = [day for day, _ in counts.items()]
    sorted_dates = sorted(ordered)
    unique = set(counts)

    duplicates = sorted(day for day, n in counts.items() if n > 1)
    ascending = all(
        _coerce_trade_date(raw_dates[i]) < _coerce_trade_date(raw_dates[i + 1])
        for i in range(len(raw_dates) - 1)
    )

    range_start = start_date or (sorted_dates[0] if sorted_dates else None)
    range_end = end_date or (sorted_dates[-1] if sorted_dates else None)
    ignored: set[date] = (
        {_coerce_trade_date(v) for v in ignore_dates} if ignore_dates is not None else set()
    )

    non_trading = [
        day
        for day in sorted_dates
        if not is_trading_day(
            day,
            extra_holidays=extra_holidays,
            use_builtin_holidays=use_builtin_holidays,
        )
    ]
    missing: list[date] = []
    stale = False
    if range_start is not None and range_end is not None and range_start <= range_end:
        if use_builtin_holidays:
            stale = any(
                holiday_calendar_stale(date(year, 1, 1))
                for year in range(range_start.year, range_end.year + 1)
            )
        for day in trading_days_between(
            range_start,
            range_end,
            extra_holidays=extra_holidays,
            use_builtin_holidays=use_builtin_holidays,
        ):
            if day not in unique and day not in ignored:
                missing.append(day)

    return {
        "input_count": len(raw_dates),
        "unique_count": len(sorted_dates),
        "first_date": sorted_dates[0].isoformat() if sorted_dates else None,
        "last_date": sorted_dates[-1].isoformat() if sorted_dates else None,
        "duplicates": [day.isoformat() for day in duplicates],
        "is_sorted_ascending": ascending,
        "non_trading_dates": [day.isoformat() for day in non_trading],
        "missing_trading_days": [day.isoformat() for day in missing],
        "calendar_stale": stale,
    }
