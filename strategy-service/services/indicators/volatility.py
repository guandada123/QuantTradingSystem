"""技术指标 — 波动类：布林带（Bollinger Bands）。"""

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
        return (), (), ()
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
