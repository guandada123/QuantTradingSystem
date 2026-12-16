"""Tushare 基本面缓存、时区与基础转换工具（_resolve_cn_tz / _market_hour / _FUNDAMENTAL_CACHE 等）。"""

import math
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .config import (
    FUNDAMENTAL_CACHE_MAX,
    FUNDAMENTAL_CACHE_TTL_IN_REFRESH,
    FUNDAMENTAL_CACHE_TTL_SECONDS,
    FUNDAMENTAL_REFRESH_HOURS,
)


# 2026-10-28 修复（CI 首暴）／2026-10-29 勘误（见 CHANGELOG 2026-10-29 条目）：
# 上面的「15:00–17:00」指的是**交易所本地时间（北京时间）**，但原实现用
# `datetime.now().hour` —— 取的是**容器本地时区**。本仓 docker-compose 已设
# `TZ=Asia/Shanghai`，所以**部署栈行为本来是对的**；真实缺陷是「正确性依赖一个环境变量」：
# 只要环境缺 TZ（CI runner、裸 python、新编排、换基础镜像），窗口就静默漂到北京 23:00–01:00。
# 与 `shared/trading_calendar.py` 的 CN_TZ 同一口径，不用裸 now()。
#
# ⚠️ 2026-10-29：`ZoneInfo("Asia/Shanghai")` 是**模块顶层**求值，目标环境缺 tzdata 会直接
# ImportError 打挂整个 quote_provider（经 `__init__ → factory` 传染所有行情调用方）。
# 当前靠 requirements.lock 里的 `tzdata`（传递依赖）兜住，但把可用性押在传递包上不稳 →
# 抽成函数并兜底固定偏移：中国**无夏令时**，`UTC+08:00` 与 Asia/Shanghai 等价。
def _resolve_cn_tz():
    """解析交易所时区；缺 tzdata 时退回 UTC+08:00（中国无 DST，语义等价）。"""
    try:
        return ZoneInfo("Asia/Shanghai")
    except Exception:  # noqa: BLE001 —— 缺 tzdata / 时区名变更都走兜底，不能让 import 崩
        return timezone(timedelta(hours=8))


CN_TZ = _resolve_cn_tz()


def _market_hour() -> int:
    """当前**交易所**小时（北京时区）。判定与交易日相关的时刻一律走这里，不用裸 now()。"""
    return datetime.now(CN_TZ).hour


_FUNDAMENTAL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _fundamental_cache_ttl() -> int:
    """按**交易所时区**当前时刻返回缓存有效期（秒）"""
    hour = _market_hour()
    start, end = FUNDAMENTAL_REFRESH_HOURS
    return (
        FUNDAMENTAL_CACHE_TTL_IN_REFRESH if start <= hour < end else FUNDAMENTAL_CACHE_TTL_SECONDS
    )


def _evict_if_full() -> None:
    """容量超限时淘汰最早插入的四分之一（dict 保持插入顺序）"""
    if len(_FUNDAMENTAL_CACHE) < FUNDAMENTAL_CACHE_MAX:
        return
    for _ in range(max(FUNDAMENTAL_CACHE_MAX // 4, 1)):
        if not _FUNDAMENTAL_CACHE:
            return
        _FUNDAMENTAL_CACHE.pop(next(iter(_FUNDAMENTAL_CACHE)), None)


def _safe_float(value: Any):
    """空值/NaN → None。

    2026-10-23：Tushare 对亏损股的 pe_ttm 返回空值，此前 `float(None)` 抛 TypeError
    被 except 吞掉，导致整条记录丢弃 —— 实测 2026-10-22 有 1632/5570 只（29%）受影响，
    它们的 PB/PS/市值都是有效值却拿不到。改为逐字段降级为 None。
    """
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(num) else num
