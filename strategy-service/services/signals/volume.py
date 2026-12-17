"""量能类策略信号：VWM、OBV。"""

from __future__ import annotations

import math

from .. import indicators

# ============================================================
# VWM — 成交量加权动量策略
# 当前市场环境（AI/算力/半导体主线）定制的趋势突破策略。
# 核心逻辑：价格趋势确认 + 成交量放大验证 + RSI 情绪过滤
# ============================================================


def _signal_vwm(closes: list[float], volumes: list[float], params: dict) -> list[int]:
    """成交量加权动量策略信号

    短线动量策略，专为 A 股趋势行情设计。

    SELL（全部满足）：Close<MA5 且 MA5<MA20 —— 趋势破位+死叉滤除噪声
    BUY（全部满足）：Close>MA5>MA20 + Vol>=MA_Vol + RSI 50-80 + 趋势刚启动
    """
    ma_fast = params.get("ma_fast", 5)
    ma_slow = params.get("ma_slow", 20)
    volume_period = params.get("volume_period", 20)
    vol_multiplier_buy = params.get("vol_multiplier_buy", 1.0)
    vol_multiplier_sell = params.get("vol_multiplier_sell", 0.4)
    rsi_period = params.get("rsi_period", 14)
    rsi_overbought = params.get("rsi_overbought", 80)
    rsi_oversold_threshold = params.get("rsi_oversold_threshold", 50)

    close_ma_fast = indicators.calculate_ma(closes, ma_fast)
    close_ma_slow = indicators.calculate_ma(closes, ma_slow)
    vol_ma = indicators.calculate_volume_ma(volumes, volume_period)
    rsi_values = indicators.calculate_rsi(closes, rsi_period)

    n = min(len(closes), len(close_ma_fast), len(close_ma_slow), len(vol_ma), len(rsi_values))
    signals: list[int] = [0] * n
    start = max(ma_slow, volume_period, rsi_period)

    for i in range(start, n):
        if any(
            math.isnan(x) for x in [close_ma_fast[i], close_ma_slow[i], vol_ma[i], rsi_values[i]]
        ):
            continue

        # SELL: Close 跌破快线 + 均线死叉（滤除短期噪声）
        if closes[i] < close_ma_fast[i] and close_ma_fast[i] < close_ma_slow[i]:
            signals[i] = -1

        # BUY: 价量配合向上突破
        elif (
            closes[i] > close_ma_fast[i]  # 短期向上
            and close_ma_fast[i] > close_ma_slow[i]  # 多头排列
            and volumes[i] > vol_ma[i] * vol_multiplier_buy  # 放量确认
            and rsi_values[i] > rsi_oversold_threshold  # 非超卖
            and rsi_values[i] < rsi_overbought  # 非超买
            and i > start
            and closes[i - 1] <= close_ma_fast[i - 1]  # 趋势刚启动（前一交易日未站稳快线）
        ):
            signals[i] = 1

    return signals


# ============================================================
# OBV / VPD — 量价背离策略
# ============================================================


def _signal_obv(closes: list[float], volumes: list[float], params: dict) -> list[int]:
    """OBV 量价背离策略信号

    核心逻辑：
      量价同步 → 趋势确认
      量价背离 → 反转预警

    BUY 条件（任一）：
      1. OBV↑ + Price↑ + 放量  —— 量价同步上涨（趋势健康）
      2. 价格低位 + OBV未创新低  —— 底部背离（卖压衰竭）

    SELL 条件（任一）：
      1. OBV↓ + Price↓ + 缩量  —— 量价同步下跌（趋势走弱）
      2. 价格高位 + OBV未创新高  —— 顶部背离（买盘衰竭）
    """
    lookback = params.get("lookback", 20)
    obv_period = params.get("obv_period", 20)
    vol_surge_mult = params.get("vol_surge_mult", 1.3)

    obv, obv_ma = indicators.calculate_obv(closes, volumes, obv_period)
    vol_ma = indicators.calculate_volume_ma(volumes, obv_period)

    n = min(len(closes), len(obv), len(obv_ma), len(vol_ma))
    signals: list[int] = [0] * n
    start = lookback + obv_period

    for i in range(start, n):
        if i < lookback or i < 2:
            continue

        # 确保前 lookback 天的索引有效
        obv_start = max(0, i - lookback + 1)
        recent_obv = obv[obv_start : i + 1]

        # OBV 趋势方向
        half = max(1, lookback // 2)
        obv_half_start = max(0, i - half + 1)
        obv_prior_start = max(0, i - lookback + 1)
        recent_obv = obv[obv_half_start : i + 1]
        prior_obv = obv[obv_prior_start:obv_half_start]
        obv_recent_avg = sum(recent_obv) / len(recent_obv)
        obv_prior_avg = sum(prior_obv) / len(prior_obv) if prior_obv else obv_recent_avg
        obv_up = obv_recent_avg > obv_prior_avg
        # 2026-12-17 修复：底部/顶部背离须按「OBV 是否创新低/新高」判定；
        # 原买入条件写 not obv_up（OBV 同步走弱，方向相反），无法表达底部背离。
        obv_no_new_high = bool(prior_obv) and max(recent_obv) <= max(prior_obv)
        obv_no_new_low = bool(prior_obv) and min(recent_obv) >= min(prior_obv)

        # 成交量确认
        vol_surge = False
        if i >= obv_period and vol_ma[i] > 0:
            vol_surge = volumes[i] > vol_ma[i] * vol_surge_mult

        # 价格位置：背离要求价格真正创出前窗新低/新高（原 at_low/at_high 2% 容差在
        # 低波动横盘中几乎恒真，会把普通反弹当底部背离连续发 BUY）
        prior_closes = closes[obv_prior_start:obv_half_start]
        price_new_low = bool(prior_closes) and closes[i] < min(prior_closes)
        price_new_high = bool(prior_closes) and closes[i] > max(prior_closes)

        # 价格趋势
        price_recent = sum(closes[obv_half_start : i + 1]) / (i - obv_half_start + 1)
        price_prior = sum(closes[obv_prior_start:obv_half_start]) / max(
            1, obv_half_start - obv_prior_start
        )
        price_up = price_recent > price_prior

        # 信号
        if (price_up and obv_up and vol_surge) or (
            price_new_low and not price_up and obv_up and obv_no_new_low
        ):
            signals[i] = 1
        elif (price_new_high and price_up and not obv_up and obv_no_new_high) or (
            not price_up and not obv_up and not vol_surge
        ):
            signals[i] = -1

    return signals
