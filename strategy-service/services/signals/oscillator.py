"""摆动与超买超卖类策略信号：RSI、KDJ、Bollinger（BBR）。"""

from __future__ import annotations

import math

from .. import indicators

# ============================================================
# RSI — 超买超卖
# ============================================================


def _signal_rsi(closes: list[float], params: dict) -> list[int]:
    """RSI超买超卖信号"""
    period = params.get("period", 14)
    oversold = params.get("oversold", 30)
    overbought = params.get("overbought", 70)

    rsi_values = indicators.calculate_rsi(closes, period)
    n = len(closes)
    signals: list[int] = [0] * n

    # 2026-12-17 修复：rsi[:period] 是 50.0 占位（calculate_rsi 的预热填充），
    # 首个真实 RSI 在 index=period。原循环从 period 起 → i=period 时拿占位 50.0
    # 当「前值」比较，连跌 14 天后第 15 天 RSI=0 立刻发 BUY（上涨侧同理会发 SELL），
    # 是假交叉。改为从 period+1 起，保证比较的两侧都是真实 RSI。
    # 同族口径：_signal_kdj 从 period+k_smooth 起、_signal_macd 从 slow+signal 起，均跳过预热。
    for i in range(period + 1, min(n, len(rsi_values))):
        # RSI下穿超卖线 → 买入
        if rsi_values[i] < oversold and rsi_values[i - 1] >= oversold:
            signals[i] = 1
        # RSI上穿超买线 → 卖出
        elif rsi_values[i] > overbought and rsi_values[i - 1] <= overbought:
            signals[i] = -1

    return signals


# ============================================================
# KDJ — 金叉/死叉
# ============================================================


def _signal_kdj(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    params: dict,
) -> list[int]:
    """KDJ金叉/死叉信号"""
    period = params.get("period", 9)
    k_smooth = params.get("k_smooth", 3)
    d_smooth = params.get("d_smooth", 3)

    k_vals, d_vals, j_vals = indicators.calculate_kdj(
        closes, highs, lows, period, k_smooth, d_smooth
    )
    n = len(closes)
    signals: list[int] = [0] * n

    for i in range(period + k_smooth, n):
        # K上穿D + J<40(超卖区) → 买入
        if k_vals[i] > d_vals[i] and k_vals[i - 1] <= d_vals[i - 1] and j_vals[i] < 40:
            signals[i] = 1
        # K下穿D + J>60(超买区) → 卖出
        elif k_vals[i] < d_vals[i] and k_vals[i - 1] >= d_vals[i - 1] and j_vals[i] > 60:
            signals[i] = -1

    return signals


# ============================================================
# BBR — 布林带均值回归（Bollinger Mean Reversion）
# 与 VWM（动量）互补：VWM 抓趋势，BBR 抓超买超卖回归。
# ============================================================


def _signal_bollinger(closes: list[float], params: dict) -> list[int]:
    """布林带均值回归策略信号

    核心：价格触及布林带极端 + RSI 确认超买超卖 → 赌回归中轨。

    BUY 条件（全部满足）：
      1. Close <= Lower Band          —— 下触布林下轨（超卖）
      2. RSI(14) < rsi_oversold       —— RSI 确认超卖
      3. 前一交易日 Close > Lower Band —— 刚跌破下轨（新鲜信号）

    SELL 条件（任一满足）：
      1. Close >= Middle Band          —— 回归中轨（止盈）
      2. Close >= Upper Band AND RSI > rsi_overbought  —— 触上轨+超买
    """
    period = params.get("period", 20)
    std_mult = params.get("std_mult", 2.0)
    rsi_period = params.get("rsi_period", 14)
    rsi_oversold = params.get("rsi_oversold", 35)
    rsi_overbought = params.get("rsi_overbought", 65)

    middle, upper, lower = indicators.calculate_bollinger(closes, period, std_mult)
    rsi_values = indicators.calculate_rsi(closes, rsi_period)

    n = min(len(closes), len(middle), len(upper), len(lower), len(rsi_values))
    signals: list[int] = [0] * n
    start = period + rsi_period

    for i in range(start, n):
        if any(math.isnan(x) for x in [middle[i], upper[i], lower[i], rsi_values[i]]):
            continue
        # 零带宽（价格完全横盘/停牌回填）下轨=上轨=收盘价，"触上轨"恒真 → 每天发 SELL。
        # 无波动即无均值回归可言，跳过。
        if upper[i] - lower[i] <= 0:
            continue

        # BUY: 跌破下轨 + RSI 超卖确认 + 刚突破
        if closes[i] <= lower[i] and rsi_values[i] < rsi_oversold and closes[i - 1] > lower[i - 1]:
            signals[i] = 1

        # SELL: 触上轨止盈（均值回归完成）|| RSI超买+中轨之上
        if closes[i] >= upper[i] or closes[i] >= middle[i] and rsi_values[i] > rsi_overbought:
            signals[i] = -1

    return signals
