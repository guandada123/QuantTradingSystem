"""波动率与事件突破类策略信号：VBM、VPB。"""

from __future__ import annotations

import math

from .. import indicators

# VBM — Volatility Breakout Momentum（v2.1 新增）


def _ma_over_valid(series: list[float], period: int) -> list[float]:
    """对序列中从首个非 NaN 起的有效段求 MA，NaN 前缀原样保留。

    2026-12-17：ATR 预热期满 NaN；`calculate_ma` 的前缀和会被 NaN 污染 → 全 NaN。
    这里只在有效段上滚动求均值，信号判断再用 isnan 守卫。
    """
    n = len(series)
    if period <= 0:
        return [float("nan")] * n
    first = next((i for i, v in enumerate(series) if not math.isnan(v)), n)
    if n - first < period:
        return [float("nan")] * n
    out = [float("nan")] * n
    valid_ma = indicators.calculate_ma(series[first:], period)
    out[first:] = valid_ma
    return out


_VBM_DEFAULT = {
    "roc_period": 5,
    "vol_lookback": 20,
    "atr_period": 14,
    "roc_threshold": 0.03,
    "vol_mult": 1.2,
    "atr_mult": 1.0,
    "rsi_upper": 70,
    "rsi_lower": 30,
}


def _signal_vbm(
    closes: list[float], highs: list[float], lows: list[float], volumes: list[float], params: dict
) -> list[int]:
    """VBM — Volatility Breakout Momentum 短线动量突破策略"""
    lookback = params.get("roc_period", _VBM_DEFAULT["roc_period"])
    vol_lookback = params.get("vol_lookback", _VBM_DEFAULT["vol_lookback"])
    atr_period = params.get("atr_period", _VBM_DEFAULT["atr_period"])
    roc_threshold = params.get("roc_threshold", _VBM_DEFAULT["roc_threshold"])
    vol_mult = params.get("vol_mult", _VBM_DEFAULT["vol_mult"])
    rsi_upper = params.get("rsi_upper", _VBM_DEFAULT["rsi_upper"])

    n = len(closes)
    signals: list[int] = [0] * n
    if n <= max(lookback, vol_lookback, atr_period) + 5:
        return signals
    atr = indicators.calculate_atr(highs, lows, closes, atr_period)
    vol_ma = indicators.calculate_volume_ma(volumes, vol_lookback)
    rsi = indicators.calculate_rsi(closes, atr_period)
    atr_ma = _ma_over_valid(atr, vol_lookback)
    start = max(lookback, vol_lookback, atr_period)
    for i in range(start, n):
        if any(math.isnan(x) for x in [atr[i], atr_ma[i], vol_ma[i], rsi[i]]):
            continue
        roc = (
            (closes[i] - closes[i - lookback]) / closes[i - lookback]
            if closes[i - lookback] > 0
            else 0
        )
        vol_ok = vol_ma[i] > 0 and volumes[i] > vol_ma[i] * vol_mult
        atr_ok = atr_ma[i] > 0 and atr[i] > atr_ma[i]
        rsi_val = rsi[i] if i < len(rsi) else 50
        if roc > roc_threshold and vol_ok and atr_ok and rsi_val < rsi_upper:
            signals[i] = 1
        elif roc < -roc_threshold or rsi_val > rsi_upper + 10:
            signals[i] = -1
    return signals


# ============================================================
# VPB — 量价事件突破策略 (Volume-Price Event Breakout)
# 填补现有策略的事件驱动 + 形态突破缺口。
# 双阶段确认架构：
#   Stage 1: 事件检测（成交量/波动率/跳空异常）
#   Stage 2: 突破确认（价格突破区间 + RSI/量过滤）
# 退出：ATR 动态跟踪止损 + 最大持有期限
# ============================================================


def _signal_vpb(
    closes: list[float], highs: list[float], lows: list[float], volumes: list[float], params: dict
) -> list[int]:
    """VPB 量价事件突破策略信号

    核心逻辑——只交易"有事发生"的突破：

    BUY 条件（全部满足）：
      1. 事件激活：成交量激增 OR 波动率扩张 OR 跳空
      2. 突破确认：价格突破前N日区间最高价
      3. 日内强势：收盘在当日区间上半部 (close > mid)
      4. RSI 非超买 + 放量确认

    SELL 条件（任一满足，优先级从高到低）：
      1. 价格跌破前N日区间最低价（趋势反转）
      2. 固定止盈触发 (take_profit_pct) [v2.2+]
      3. 最高点回撤止损 (trailing_stop_pct) [v2.2+]
      4. ATR 硬止损（防跳空/极端波动） [保留]
      5. 最大持有天数到期 (max_hold_days)
      6. RSI 超买 + 跌破短期均线（动量衰竭）
    """
    # ---------- 参数提取 ----------
    # 事件检测参数
    event_lookback = params.get("event_lookback", 20)
    vol_surge_mult = params.get("vol_surge_mult", 1.5)
    atr_surge_mult = params.get("atr_surge_mult", 1.3)
    gap_threshold = params.get("gap_threshold", 0.02)

    # 突破确认参数
    breakout_lookback = params.get("breakout_lookback", 15)
    confirm_bars = params.get("confirm_bars", 1)  # 突破后等待确认天数
    require_volume = params.get("require_volume", True)  # 突破日是否要求放量
    vol_confirm_mult = params.get("vol_confirm_mult", 1.0)  # 突破日成交量倍数

    # 过滤参数
    rsi_overbought = params.get("rsi_overbought", 75)
    rsi_lower_bound = params.get("rsi_lower_bound", 40)
    min_price = params.get("min_price", 1.0)

    # v2.3 趋势过滤（减少假突破）
    trend_filter = params.get("trend_filter", True)  # 是否启用趋势过滤
    trend_ma = params.get("trend_ma", 200)  # 长期均线周期
    combined_event = params.get("combined_event", False)  # 是否要求多重事件确认

    # 退出参数（v2.2 增强版）
    max_hold_days = params.get("max_hold_days", 15)
    atr_mult_stop = params.get("atr_mult_stop", 2.0)
    rsi_trend_exit = params.get("rsi_trend_exit", 80)  # RSI超买+破均线
    ma_exit_period = params.get("ma_exit_period", 10)  # 短期均线跟踪
    # v2.2 新增退出参数
    trailing_stop_pct = params.get("trailing_stop_pct", 0.06)  # 从最高点回撤6%止损
    take_profit_pct = params.get("take_profit_pct", 0.15)  # 15%固定止盈
    use_enhanced_exits = params.get("use_enhanced_exits", True)  # 使用增强版退出机制

    n = len(closes)
    signals: list[int] = [0] * n
    max_required = max(event_lookback, breakout_lookback, 20)
    if n <= max_required + 5:
        return signals

    # ---------- 预计算 ----------
    # 成交量均线
    vol_ma = indicators.calculate_volume_ma(volumes, event_lookback)

    # ATR (Average True Range) — 共享 canonical 实现，预热期为 NaN（不再填 0）
    atr = indicators.calculate_atr(highs, lows, closes, 14)

    # ATR 均线（用于波动率事件检测）
    atr_ma = _ma_over_valid(atr, event_lookback)

    # RSI 与 closes 等长（calculate_rsi 已修复对齐，无需补 NaN）
    rsi_values = list(indicators.calculate_rsi(closes, 14))

    # 短期均线（用于趋势退出判断）
    short_ma = indicators.calculate_ma(closes, ma_exit_period)

    # v2.3 长期均线（用于趋势过滤）
    if trend_filter:
        long_ma = indicators.calculate_ma(closes, trend_ma)
    else:
        long_ma = [0.0] * n

    # ---------- 滚动窗口事件检测 + 突破确认 ----------
    # 使用滑动窗口：维护区间最高/最低的单调队列优化
    from collections import deque

    range_high_q: deque[int] = deque()  # 单调递减，breakout_lookback 窗口新高
    range_low_q: deque[int] = deque()  # 单调递增，breakout_lookback 窗口新低

    # 事件标记：0=无事件, 1=成交量爆发, 2=波动率扩张, 3=跳空
    event_flags = [0] * n

    # 每个位置的窗口极值（用于第二轮信号生成）
    range_high_vals = [0.0] * n
    range_low_vals = [0.0] * n

    for i in range(n):
        # ---- 窗口维护 ----
        while range_high_q and range_high_q[0] <= i - breakout_lookback:
            range_high_q.popleft()
        while range_low_q and range_low_q[0] <= i - breakout_lookback:
            range_low_q.popleft()

        while range_high_q and highs[range_high_q[-1]] <= highs[i]:
            range_high_q.pop()
        range_high_q.append(i)

        while range_low_q and lows[range_low_q[-1]] >= lows[i]:
            range_low_q.pop()
        range_low_q.append(i)

        # 保存当前位置的窗口极值（第二轮用）
        range_high_vals[i] = highs[range_high_q[0]]
        range_low_vals[i] = lows[range_low_q[0]]

        # ---- 事件检测 (i >= max_required) ----
        if i < max_required:
            continue

        vol_ok = vol_ma[i] > 0 and volumes[i] > vol_ma[i] * vol_surge_mult
        atr_ok = atr_ma[i] > 0 and atr[i] > atr_ma[i] * atr_surge_mult
        gap_ok = abs(closes[i] - closes[i - 1]) / max(closes[i - 1], 0.01) > gap_threshold

        if combined_event:
            # v2.3: 要求多重事件确认（至少两个事件同时触发）
            event_score = sum([vol_ok, atr_ok, gap_ok])
            if event_score >= 2:
                event_flags[i] = 4  # 复合事件
        elif vol_ok:
            event_flags[i] = 1
        elif atr_ok:
            event_flags[i] = 2
        elif gap_ok:
            event_flags[i] = 3

    # ---------- 信号生成 ----------
    max_idx = n
    # 跟踪持仓天数（用于 max_hold_days 退出）
    entry_day: dict[int, float] = {}  # idx -> entry price

    # v2.2: 跟踪每笔持仓的期间最高价（用于最高点回撤止损）
    entry_highest: dict[int, float] = {}  # idx -> highest_close_since_entry

    # 假突破跟踪：突破后需要 confirm_bars 天确认
    pending_entries: list[tuple[int, float]] = []  # (idx, entry_price) 待确认

    for i in range(max_required + 1, max_idx):
        if math.isnan(short_ma[i]):
            continue

        # === 检查已有持仓是否需要卖出 ===
        remove_entries = []
        for entry_idx, entry_price in list(entry_day.items()):
            # 条件1: 跌破前N日最低价（趋势反转）
            # 2026-12-17 修复：range_low_vals[i] 是含当日的窗口最低价，而 lows[i] <=
            # closes[i]（当日收盘不可能低于当日最低），该判定在数学上不可达
            # （实测 3960 根 0 次命中，改用前日窗口后 246 次）。与本函数底部
            # 「跌破前N日最低价」同口径，改用前一日窗口 + 同款 0.1% 容差。
            prev_window_low = range_low_vals[i - 1] if i > 0 else 0.0
            if closes[i] < prev_window_low * 0.999:
                signals[i] = -1
                remove_entries.append(entry_idx)
                continue

            if use_enhanced_exits:
                # 更新期间最高价
                entry_highest[entry_idx] = max(entry_highest.get(entry_idx, entry_price), closes[i])

                # 条件2a: 固定止盈（优先）
                if (closes[i] - entry_price) / entry_price >= take_profit_pct:
                    signals[i] = -1
                    remove_entries.append(entry_idx)
                    continue

                # 条件2b: 最高点回撤止损（锁定利润，替代原 ATR 固定止损）
                trail_stop = entry_highest[entry_idx] * (1 - trailing_stop_pct)
                if closes[i] < trail_stop:
                    signals[i] = -1
                    remove_entries.append(entry_idx)
                    continue

                # 条件2c: ATR 硬止损（防跳空/极端波动 — 仍保留作为地板保护）
                stop_price = entry_price - atr[i] * atr_mult_stop
                if closes[i] < stop_price:
                    signals[i] = -1
                    remove_entries.append(entry_idx)
                    continue
            else:
                # 原版：ATR 固定止损
                stop_price = entry_price - atr[i] * atr_mult_stop
                if closes[i] < stop_price:
                    signals[i] = -1
                    remove_entries.append(entry_idx)
                    continue

            # 条件3: 最大持有天数
            hold_days = i - entry_idx
            if hold_days >= max_hold_days:
                signals[i] = -1
                remove_entries.append(entry_idx)
                continue

            # 条件4: RSI 超买 + 跌破短期均线（动量衰竭）
            if (
                rsi_values[i] > rsi_trend_exit
                and closes[i] < short_ma[i]
                and closes[i - 1] >= short_ma[i - 1]
            ):
                signals[i] = -1
                remove_entries.append(entry_idx)
                continue

        for idx in remove_entries:
            del entry_day[idx]

        # 已有持仓则不再开新仓
        if entry_day:
            continue

        # === 已产生卖出信号则不再开仓 ===
        if signals[i] == -1:
            continue

        # === 检查待确认突破 ===
        new_pending = []
        for pidx, pprice in pending_entries:
            if i - pidx >= confirm_bars:
                # 确认期内始终未跌破区间上轨 → 确认突破
                min_price_since = min(lows[pidx : i + 1])
                if min_price_since >= pprice * 0.98:  # 允许 2% 回踩
                    # 2026-12-17 修复未来函数：确认结果只有第 i 日收盘后才可知，
                    # 信号必须落在确认日 i（按 i 日价入场），不得回填到突破日 pidx。
                    signals[i] = 1
                    entry_day[i] = closes[i]
                # 无论确认与否，移除该待办
                continue
            new_pending.append((pidx, pprice))
        pending_entries = new_pending

        # === 新开仓信号检测 ===
        if event_flags[i] == 0:
            continue  # 无事件不交易

        # 事件已发生，检查突破确认
        # 使用前一根K线的窗口极值（排除当前K线本身）
        # 避免当前K线自身创出新高/新低导致条件永远无法满足
        prev_range_high = range_high_vals[i - 1] if i > 0 else 0.0
        range_low = range_low_vals[i]

        # 日内强度: 收盘接近区间上半部
        mid_price = (highs[i] + lows[i]) / 2
        intraday_strong = closes[i] > mid_price

        if not intraday_strong:
            continue

        # BUY: 突破前N日最高价（与上一K线的窗口最高价比较）
        if closes[i] > prev_range_high * 1.001:  # 0.1% 容差
            # v2.3 趋势过滤：价格必须在长期均线之上
            if trend_filter and closes[i] <= long_ma[i]:
                continue

            # RSI 过滤
            if rsi_values[i] > rsi_overbought:
                continue

            # 成交量确认
            if require_volume and vol_ma[i] > 0:
                if volumes[i] < vol_ma[i] * vol_confirm_mult:
                    continue

            # 价格过滤（避免仙股）
            if closes[i] < min_price:
                continue

            # RSI 过低也不买（可能是恐慌性下跌后的反抽）
            if rsi_values[i] < rsi_lower_bound:
                continue

            if confirm_bars > 0:
                # 需要确认：先加入待办列表
                pending_entries.append((i, prev_range_high))
            else:
                # 无需确认：直接发信号
                signals[i] = 1
                entry_day[i] = closes[i]

        # SELL: 跌破前N日最低价（事件驱动的反方向）
        # 使用前一根K线的窗口最低价（排除当前K线自身拉低窗口的情况）
        range_low_prev = range_low_vals[i - 1] if i > 0 else 0.0
        if closes[i] < range_low_prev * 0.999:
            signals[i] = -1

    return signals
