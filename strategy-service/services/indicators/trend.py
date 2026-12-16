"""技术指标 — 趋势类：ADX / DMI（含 LRU 缓存）。"""

from __future__ import annotations

import functools

# ============================================================
# ADX / DMI — 平均趋向指标（Wilder 平滑法）
#  +DI: 正向趋向指标（衡量上涨力度）
#  -DI: 负向趋向指标（衡量下跌力度）
#  ADX: 平均趋向指数（衡量趋势强度）
# ============================================================


def calculate_adx(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    period: int = 14,
) -> tuple[list[float], list[float], list[float]]:
    """计算 ADX / DMI 指标（Wilder 原始平滑法）

    Args:
        highs: 最高价序列
        lows: 最低价序列
        closes: 收盘价序列
        period: 周期，默认 14

    Returns:
        (plus_di, minus_di, adx) 三元组，前 period*2-1 个值为 NaN
    """
    mid_t, up_t, low_t = _cached_adx(tuple(highs), tuple(lows), tuple(closes), period)
    return list(mid_t), list(up_t), list(low_t)


@functools.lru_cache(maxsize=64)
def _cached_adx(
    highs: tuple[float, ...],
    lows: tuple[float, ...],
    closes: tuple[float, ...],
    period: int = 14,
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    n = len(closes)
    plus_di = [0.0] * n
    minus_di = [0.0] * n
    adx = [0.0] * n

    tr = [0.0] * n
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n

    for i in range(1, n):
        hl = highs[i] - lows[i]
        hc = abs(highs[i] - closes[i - 1])
        lc = abs(lows[i] - closes[i - 1])
        tr[i] = max(hl, hc, lc)

        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]

        if up_move > down_move and up_move > 0:
            plus_dm[i] = up_move
        else:
            plus_dm[i] = 0

        if down_move > up_move and down_move > 0:
            minus_dm[i] = down_move
        else:
            minus_dm[i] = 0

    # Wilder 平滑（类似 RSI 的平滑方法）
    smooth_tr = [0.0] * n
    smooth_plus_dm = [0.0] * n
    smooth_minus_dm = [0.0] * n
    dx = [0.0] * n

    # 第一个平滑值用 SMA
    smooth_tr[period] = sum(tr[1 : period + 1]) / period
    smooth_plus_dm[period] = sum(plus_dm[1 : period + 1]) / period
    smooth_minus_dm[period] = sum(minus_dm[1 : period + 1]) / period

    # Wilder 递推
    for i in range(period + 1, n):
        smooth_tr[i] = smooth_tr[i - 1] - smooth_tr[i - 1] / period + tr[i]
        smooth_plus_dm[i] = smooth_plus_dm[i - 1] - smooth_plus_dm[i - 1] / period + plus_dm[i]
        smooth_minus_dm[i] = smooth_minus_dm[i - 1] - smooth_minus_dm[i - 1] / period + minus_dm[i]

    # +DI / -DI / DX
    for i in range(period, n):
        if smooth_tr[i] > 0:
            plus_di[i] = (smooth_plus_dm[i] / smooth_tr[i]) * 100
            minus_di[i] = (smooth_minus_dm[i] / smooth_tr[i]) * 100
        di_sum = plus_di[i] + minus_di[i]
        if di_sum > 0:
            dx[i] = abs(plus_di[i] - minus_di[i]) / di_sum * 100

    # ADX = Wilder 平滑 DX
    adx_start = period * 2 - 1
    if adx_start < n:
        adx[adx_start] = sum(dx[period:adx_start]) / (period - 1)
        for i in range(adx_start + 1, n):
            adx[i] = adx[i - 1] - adx[i - 1] / period + dx[i] / period

    # NaN 标记
    nan = float("nan")
    for i in range(min(adx_start, n)):
        plus_di[i] = nan
        minus_di[i] = nan
        adx[i] = nan

    return tuple(plus_di), tuple(minus_di), tuple(adx)
