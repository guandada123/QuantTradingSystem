"""技术指标 — 波动类：布林带（Bollinger Bands）与 ATR（平均真实波幅）。"""

from __future__ import annotations

import functools
import math

# ============================================================
# Bollinger Bands — 布林带（中轨/上轨/下轨）
# ============================================================


def calculate_bollinger(
    prices: list[float], period: int = 20, std_mult: float = 2.0
) -> tuple[list[float], list[float], list[float]]:
    """计算布林带（O(n) 前缀和加速）

    Args:
        prices: 价格序列
        period: 周期，默认 20
        std_mult: 标准差倍数，默认 2.0

    Returns:
        (middle, upper, lower) 三元组，前 period-1 个值为 NaN
    """
    mid_t, up_t, low_t = _cached_bollinger(tuple(prices), period, std_mult)
    return list(mid_t), list(up_t), list(low_t)


@functools.lru_cache(maxsize=64)
def _cached_bollinger(
    prices: tuple[float, ...], period: int, std_mult: float
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    """LRU 缓存的布林带实现"""
    n = len(prices)
    if period <= 0:
        empty_p = tuple(float("nan") for _ in range(n))
        return empty_p, empty_p, empty_p
    if n < period:
        empty = tuple(float("nan") for _ in range(n))
        return empty, empty, empty

    # 前缀和
    prefix = [0.0]
    for p in prices:
        prefix.append(prefix[-1] + p)

    # 前缀平方和（用于计算标准差）
    prefix_sq = [0.0]
    for p in prices:
        prefix_sq.append(prefix_sq[-1] + p * p)

    middle: list[float] = [float("nan")] * (period - 1)
    upper: list[float] = [float("nan")] * (period - 1)
    lower: list[float] = [float("nan")] * (period - 1)

    for i in range(period - 1, n):
        # 均值
        sma = (prefix[i + 1] - prefix[i + 1 - period]) / period
        middle.append(sma)

        # 标准差 = sqrt(E[X²] - E[X]²)
        sum_sq = prefix_sq[i + 1] - prefix_sq[i + 1 - period]
        variance = sum_sq / period - sma * sma
        std = math.sqrt(max(variance, 0))

        upper.append(sma + std_mult * std)
        lower.append(sma - std_mult * std)

    return tuple(middle), tuple(upper), tuple(lower)


# ============================================================
# ATR — 平均真实波幅（Wilder 平滑）
# ============================================================


def calculate_atr(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    period: int = 14,
) -> list[float]:
    """计算 ATR（Average True Range，Wilder 平滑法）

    Args:
        highs: 最高价序列
        lows: 最低价序列
        closes: 收盘价序列
        period: 周期，默认 14

    Returns:
        ATR 列表，前 period 个值为 NaN（数据不足时返回等长全 NaN）

    2026-12-17 新增：原 VBM/VPB 两个策略各写一份 ATR 且预热期填 0.0。
    这些 0 被 `calculate_ma(atr, ...)` 平均进 atr_ma → 窗口内 atr_ma 被系统性
    压低，`atr > atr_ma` 在预热期恒真 = 无波动扩张也会触发「波动率扩张事件」。
    统一为 canonical 实现，预热期显式 NaN，均线只在有效段上计算。
    """
    n = min(len(highs), len(lows), len(closes))
    nan = float("nan")
    if period <= 0 or n <= period:
        return [nan] * n

    tr = [0.0] * n
    for k in range(1, n):
        tr[k] = max(
            highs[k] - lows[k],
            abs(highs[k] - closes[k - 1]),
            abs(lows[k] - closes[k - 1]),
        )

    atr: list[float] = [nan] * n
    atr[period] = sum(tr[1 : period + 1]) / period
    for k in range(period + 1, n):
        atr[k] = (atr[k - 1] * (period - 1) + tr[k]) / period
    return atr
