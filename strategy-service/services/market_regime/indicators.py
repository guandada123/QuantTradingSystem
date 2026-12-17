"""市场状态过滤器内部指标计算（轻量版，避免引入 indicators 模块的依赖）。"""

from __future__ import annotations

import math


def _calc_sma(prices: list[float], period: int) -> list[float]:
    """简单移动平均（前缀和 O(n)）"""
    n = len(prices)
    if n < period:
        return [float("nan")] * n
    result: list[float] = [float("nan")] * (period - 1)
    prefix = [0.0]
    for p in prices:
        prefix.append(prefix[-1] + p)
    for i in range(period - 1, n):
        result.append((prefix[i + 1] - prefix[i + 1 - period]) / period)
    return result


def _calc_adx(
    highs: list[float], lows: list[float], closes: list[float], period: int = 14
) -> list[float]:
    """计算 ADX（仅返回 ADX 值，用于趋势强度判定）。

    2026-12-17：改复用 services.indicators.trend.calculate_adx 单一实现（原轻量副本
    同样存在 Wilder 递推口径错误且用滚动 SMA 代替 Wilder 平滑）；NaN 归一为 0.0。
    """
    from services.indicators.trend import calculate_adx

    _, _, adx = calculate_adx(highs, lows, closes, period)
    return [0.0 if math.isnan(v) else v for v in adx]


def _calc_roc(prices: list[float], period: int = 20) -> list[float]:
    """计算 ROC（变动率）"""
    n = len(prices)
    result: list[float] = [0.0] * n
    for i in range(period, n):
        prev = prices[i - period]
        result[i] = (prices[i] - prev) / prev if prev != 0 else 0.0
    return result
