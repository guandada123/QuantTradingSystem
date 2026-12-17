"""技术指标 — 动量类：RSI / MACD / KDJ（含 LRU 缓存）。"""

from __future__ import annotations

import functools

# ============================================================
# RSI — 相对强弱指标（Wilder 平滑法）
# ============================================================


def calculate_rsi(prices: list[float], period: int = 14) -> list[float]:
    """计算RSI（相对强弱指标）
    内部通过 lru_cache 避免同参数重复计算。

    Args:
        prices: 价格序列
        period: RSI周期，默认14

    Returns:
        RSI值列表
    """
    return list(_cached_rsi(tuple(prices), period))


@functools.lru_cache(maxsize=256)
def _cached_rsi(prices: tuple[float, ...], period: int = 14) -> tuple[float, ...]:
    """LRU 缓存的 RSI 实现"""
    if len(prices) < period + 1 or period <= 0:
        return tuple(50.0 for _ in prices)

    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [max(d, 0) for d in deltas]
    losses = [max(-d, 0) for d in deltas]

    rsi: list[float] = [50.0] * period

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    def _value(gain: float, loss: float) -> float:
        if loss == 0:
            return 50.0 if gain == 0 else 100.0
        return 100.0 - (100.0 / (1 + gain / loss))

    # 2026-12-17 修复：原循环从 gains[period] 起算且漏掉首个有效 RSI →
    # 输出长度为 n-1，且索引 i 的值实际用了 i+1 日涨跌（信号出现未来函数）。
    # 正确：索引 period 用前 period 个 delta 的初始均值；索引 i>period 用 deltas[i-1]。
    rsi.append(_value(avg_gain, avg_loss))
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        rsi.append(_value(avg_gain, avg_loss))

    return tuple(rsi)


# ============================================================
# MACD — 异同移动平均线（DIF / DEA / 柱状线）
# ============================================================


def calculate_macd(
    prices: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[list[float], list[float], list[float]]:
    """计算MACD指标
    内部通过 lru_cache 避免同参数重复计算。

    Returns:
        (DIF, DEA, MACD柱) 三元组
    """
    dif_t, dea_t, hist_t = _cached_macd(tuple(prices), fast, slow, signal)
    return list(dif_t), list(dea_t), list(hist_t)


@functools.lru_cache(maxsize=128)
def _cached_macd(
    prices: tuple[float, ...],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    """LRU 缓存的 MACD 实现"""
    if len(prices) < slow:
        n = len(prices)
        return (tuple([0.0] * n), tuple([0.0] * n), tuple([0.0] * n))

    alpha_fast = 2.0 / (fast + 1)
    alpha_slow = 2.0 / (slow + 1)

    ema_fast: list[float] = [prices[0]]
    ema_slow: list[float] = [prices[0]]

    for i in range(1, len(prices)):
        ema_fast.append(alpha_fast * prices[i] + (1 - alpha_fast) * ema_fast[-1])
        ema_slow.append(alpha_slow * prices[i] + (1 - alpha_slow) * ema_slow[-1])

    dif = [ema_fast[i] - ema_slow[i] for i in range(len(prices))]

    dea: list[float] = [0.0] * len(prices)
    if len(prices) > signal:
        dea[signal - 1] = sum(dif[:signal]) / signal
        alpha_signal = 2.0 / (signal + 1)
        for i in range(signal, len(dif)):
            dea[i] = alpha_signal * dif[i] + (1 - alpha_signal) * dea[i - 1]

    macd_hist = [(dif[i] - dea[i]) * 2 for i in range(len(prices))]
    return tuple(dif), tuple(dea), tuple(macd_hist)


# ============================================================
# KDJ — 随机指标（K / D / J 三线）
# ============================================================


def calculate_kdj(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    period: int = 9,
    k_smooth: int = 3,
    d_smooth: int = 3,
) -> tuple[list[float], list[float], list[float]]:
    """计算KDJ指标
    内部通过 lru_cache 避免同参数重复计算。

    Returns:
        (K, D, J) 三元组
    """
    k_t, d_t, j_t = _cached_kdj(
        tuple(closes), tuple(highs), tuple(lows), period, k_smooth, d_smooth
    )
    return list(k_t), list(d_t), list(j_t)


@functools.lru_cache(maxsize=128)
def _cached_kdj(
    closes: tuple[float, ...],
    highs: tuple[float, ...],
    lows: tuple[float, ...],
    period: int = 9,
    k_smooth: int = 3,
    d_smooth: int = 3,
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    """LRU 缓存的 KDJ 实现"""
    n = len(closes)
    if period <= 0 or k_smooth <= 0 or d_smooth <= 0:
        # 2026-12-17：period<=0 时 range(-1, n) 会取空切片 max() 抛 ValueError
        empty = tuple(float("nan") for _ in range(n))
        return empty, empty, empty
    k_vals: list[float] = [50.0] * n
    d_vals: list[float] = [50.0] * n
    j_vals: list[float] = [50.0] * n

    for i in range(period - 1, n):
        high_max = max(highs[i - period + 1 : i + 1])
        low_min = min(lows[i - period + 1 : i + 1])
        if high_max == low_min:
            rsv = 50.0
        else:
            rsv = (closes[i] - low_min) / (high_max - low_min) * 100

        if i >= period:
            k_vals[i] = (k_smooth - 1) / k_smooth * k_vals[i - 1] + 1 / k_smooth * rsv
            d_vals[i] = (d_smooth - 1) / d_smooth * d_vals[i - 1] + 1 / d_smooth * k_vals[i]
        else:
            k_vals[i] = rsv
            d_vals[i] = rsv
        j_vals[i] = 3 * k_vals[i] - 2 * d_vals[i]

    return tuple(k_vals), tuple(d_vals), tuple(j_vals)
