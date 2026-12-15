"""趋势类策略信号：MA Cross、Breakout、MACD、ADX。"""

from __future__ import annotations

import math
from collections import deque

from .. import indicators

# 金叉/死叉判定浮点精度容差
_MA_EPSILON: float = 1e-10


# ============================================================
# MA Cross — 双均线金叉/死叉
# ============================================================


def _signal_ma_cross(closes: list[float], params: dict) -> list[int]:
    """双均线金叉/死叉信号"""
    ma_fast_period = params.get("ma_fast", 5)
    ma_slow_period = params.get("ma_slow", 20)
    fast_ma = indicators.calculate_ma(closes, ma_fast_period)
    slow_ma = indicators.calculate_ma(closes, ma_slow_period)

    n = len(closes)
    signals: list[int] = [0] * n
    start = max(ma_fast_period, ma_slow_period)
    eps = _MA_EPSILON

    for i in range(start, n):
        if math.isnan(fast_ma[i]) or math.isnan(slow_ma[i]):
            continue
        if math.isnan(fast_ma[i - 1]) or math.isnan(slow_ma[i - 1]):
            continue
        # 金叉买入（浮点精度容差 eps）
        if fast_ma[i] > slow_ma[i] + eps and fast_ma[i - 1] <= slow_ma[i - 1] + eps:
            signals[i] = 1
        # 死叉卖出（浮点精度容差 eps）
        elif fast_ma[i] < slow_ma[i] - eps and fast_ma[i - 1] >= slow_ma[i - 1] - eps:
            signals[i] = -1

    return signals


# ============================================================
# Breakout — N日高点突破
# ============================================================


def _signal_breakout(closes: list[float], highs: list[float], params: dict) -> list[int]:
    """突破N日高点买入信号（单调队列 O(n) 优化版）

    维护两个单调队列：
    - max_q: 单调递减队列，队首始终为当前 sliding window 中 highest 的 index
    - min_q: 单调递增队列，队首始终为当前 sliding window 中 lowest 的 index

    每步操作 O(1) 均摊，替代原来 O(lookback) 的切片全扫描。
    """
    lookback = params.get("lookback", 20)
    n = len(closes)
    signals: list[int] = [0] * n

    if n <= lookback:
        return signals

    max_q: deque[int] = deque()  # 单调递减（高->低），队首为窗口内最大值
    min_q: deque[int] = deque()  # 单调递增（低->高），队首为窗口内最小值

    for i in range(n):
        # === 信号判定（基于前 N 日窗口 [i-lookback, i-1]）===
        if i >= lookback:
            # 突破前 N 日最高价
            if highs[i] > highs[max_q[0]]:
                signals[i] = 1
            # 跌破前 N 日最低价
            if closes[i] < closes[min_q[0]]:
                signals[i] = -1

        # === 移除窗口外的过期元素（为下一次迭代准备）===
        while max_q and max_q[0] <= i - lookback:
            max_q.popleft()
        while min_q and min_q[0] <= i - lookback:
            min_q.popleft()

        # === 将当前元素加入单调队列 ===
        # max_q: 递减 — 移除尾部所有 <= 当前值 的索引
        while max_q and highs[max_q[-1]] <= highs[i]:
            max_q.pop()
        max_q.append(i)

        # min_q: 递增 — 移除尾部所有 >= 当前值 的索引
        while min_q and closes[min_q[-1]] >= closes[i]:
            min_q.pop()
        min_q.append(i)

    return signals


# ============================================================
# MACD — 金叉/死叉
# ============================================================


def _signal_macd(closes: list[float], params: dict) -> list[int]:
    """MACD金叉/死叉信号"""
    fast = params.get("fast", 12)
    slow = params.get("slow", 26)
    signal = params.get("signal", 9)

    dif, dea, _ = indicators.calculate_macd(closes, fast, slow, signal)
    n = len(closes)
    signals: list[int] = [0] * n

    for i in range(slow + signal, n):
        # DIF上穿DEA → 金叉买入
        if dif[i] > dea[i] and dif[i - 1] <= dea[i - 1]:
            signals[i] = 1
        # DIF下穿DEA → 死叉卖出
        elif dif[i] < dea[i] and dif[i - 1] >= dea[i - 1]:
            signals[i] = -1

    return signals


# ============================================================
# ADX / DMI — 趋势强度 & 方向信号
# ============================================================


def _signal_adx(
    highs: list[float], lows: list[float], closes: list[float], params: dict
) -> list[int]:
    """ADX/DMI 趋势强度策略信号

    BUY 条件（全部满足）：
      1. +DI > -DI                     —— 上涨力量主导
      2. ADX > adx_threshold           —— 趋势确认（过滤震荡）
      3. 前一日 +DI <= -DI            —— 交叉确认（趋势刚启动）

    SELL 条件（全部满足）：
      1. -DI > +DI                     —— 下跌力量主导
      2. ADX > adx_threshold           —— 趋势确认
      3. 前一日 -DI <= +DI            —— 交叉确认
    """
    period = params.get("period", 14)
    adx_threshold = params.get("adx_threshold", 22)
    cross_confirm = params.get("cross_confirm", True)

    plus_di, minus_di, adx = indicators.calculate_adx(highs, lows, closes, period)

    n = min(len(closes), len(plus_di), len(minus_di), len(adx))
    signals: list[int] = [0] * n
    start = period * 2  # ADX 需要 2*period 才稳定

    for i in range(start, n):
        if any(math.isnan(x) for x in [plus_di[i], minus_di[i], adx[i]]):
            continue

        # BUY: +DI 上穿 -DI 且 ADX 确认趋势
        if cross_confirm:
            buy_signal = (
                plus_di[i] > minus_di[i]
                and adx[i] > adx_threshold
                and plus_di[i - 1] <= minus_di[i - 1]
            )
            sell_signal = (
                minus_di[i] > plus_di[i]
                and adx[i] > adx_threshold
                and minus_di[i - 1] <= plus_di[i - 1]
            )
        else:
            buy_signal = plus_di[i] > minus_di[i] and adx[i] > adx_threshold
            sell_signal = minus_di[i] > plus_di[i] and adx[i] > adx_threshold

        if buy_signal:
            signals[i] = 1
        elif sell_signal:
            signals[i] = -1

    return signals
