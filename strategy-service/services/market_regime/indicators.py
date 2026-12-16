"""市场状态过滤器内部指标计算（轻量版，避免引入 indicators 模块的依赖）。"""

from __future__ import annotations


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
    """计算 ADX（仅返回 ADX 值，用于趋势强度判定）"""
    n = len(closes)
    adx = [0.0] * n
    if n < period * 2:
        return adx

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
        plus_dm[i] = up_move if up_move > down_move and up_move > 0 else 0
        minus_dm[i] = down_move if down_move > up_move and down_move > 0 else 0

    # Wilder 平滑
    smooth_tr = [0.0] * n
    smooth_plus = [0.0] * n
    smooth_minus = [0.0] * n
    dx = [0.0] * n

    smooth_tr[period] = sum(tr[1 : period + 1]) / period
    smooth_plus[period] = sum(plus_dm[1 : period + 1]) / period
    smooth_minus[period] = sum(minus_dm[1 : period + 1]) / period

    for i in range(period + 1, n):
        smooth_tr[i] = smooth_tr[i - 1] - smooth_tr[i - 1] / period + tr[i]
        smooth_plus[i] = smooth_plus[i - 1] - smooth_plus[i - 1] / period + plus_dm[i]
        smooth_minus[i] = smooth_minus[i - 1] - smooth_minus[i - 1] / period + minus_dm[i]

    for i in range(period, n):
        if smooth_tr[i] > 0:
            pdi = (smooth_plus[i] / smooth_tr[i]) * 100
            mdi = (smooth_minus[i] / smooth_tr[i]) * 100
            di_sum = pdi + mdi
            if di_sum > 0:
                dx[i] = abs(pdi - mdi) / di_sum * 100

    # ADX = SMA of DX
    for i in range(period * 2 - 1, n):
        adx[i] = sum(dx[i - period + 1 : i + 1]) / period

    return adx


def _calc_roc(prices: list[float], period: int = 20) -> list[float]:
    """计算 ROC（变动率）"""
    n = len(prices)
    result: list[float] = [0.0] * n
    for i in range(period, n):
        prev = prices[i - period]
        result[i] = (prices[i] - prev) / prev if prev != 0 else 0.0
    return result
