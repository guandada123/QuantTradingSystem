"""ATR 指标统一与预热期 NaN 回归测试（VBM/VPB 波动率事件误判修复）。

修复前：
  - VBM 与 VPB 各写一份 ATR，预热期填 0.0
  - `calculate_ma(atr, lookback)` 把 0 平均进窗口 → atr_ma 被系统性压低
  - 预热期 `atr > atr_ma` 恒真 = 没有波动扩张也判定「波动率扩张事件」
  - NaN 前缀若直接走 `calculate_ma` 会污染前缀和 → 全序列 NaN
"""

from __future__ import annotations

import math

import pytest
from services import indicators
from services.signals.volatility import _ma_over_valid, _signal_vbm, _signal_vpb


def _ohlc(n: int):
    closes = [100.0 + i * 0.3 for i in range(n)]
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    return closes, highs, lows


def test_calculate_atr_short_input_all_nan():
    for n in (0, 5, 14):
        res = indicators.calculate_atr([101.0] * n, [99.0] * n, [100.0] * n, 14)
        assert len(res) == n
        assert all(math.isnan(v) for v in res)


def test_calculate_atr_warmup_nan_then_wilder_values():
    closes, highs, lows = _ohlc(40)
    atr = indicators.calculate_atr(highs, lows, closes, 14)
    assert len(atr) == 40
    assert all(math.isnan(v) for v in atr[:14])
    # 恒幅 ±1、相邻收盘 +0.3：TR=2.0 → ATR 全程 2.0（Wilder 均值递推不衰减）
    assert atr[14] == pytest.approx(2.0, rel=1e-12)
    assert atr[-1] == pytest.approx(2.0, rel=1e-12)


def test_atr_ma_does_not_include_warmup_zeros():
    """修复前 atr 前 14 个 0 被平均进 atr_ma，使 atr_ma 低于真实 ATR。"""
    closes, highs, lows = _ohlc(60)
    atr = indicators.calculate_atr(highs, lows, closes, 14)
    atr_ma = _ma_over_valid(atr, 20)
    # 有效段从 index 14 开始，20 点均值最早在 14+20-1=33 出现
    assert all(math.isnan(v) for v in atr_ma[:33])
    assert atr_ma[33] == pytest.approx(2.0, rel=1e-12)
    assert atr_ma[-1] == pytest.approx(2.0, rel=1e-12)


def test_vbm_no_volatility_expansion_event_during_warmup():
    """横盘慢涨、无波动扩张：修复前预热期 atr_ok 恒真，修复后不出信号。"""
    closes = [100.0] * 25 + [101.0, 102.0, 103.0, 104.0, 105.0]
    n = len(closes)
    highs = [c + 0.5 for c in closes]
    lows = [c - 0.5 for c in closes]
    vols = [10000.0] * n
    signals = _signal_vbm(closes, highs, lows, vols, {})
    assert all(s == 0 for s in signals)


def test_vpb_no_event_during_warmup():
    closes = [100.0] * 25 + [101.0, 102.0, 103.0, 104.0, 105.0]
    n = len(closes)
    highs = [c + 0.5 for c in closes]
    lows = [c - 0.5 for c in closes]
    vols = [10000.0] * n
    signals = _signal_vpb(closes, highs, lows, vols, {"trend_filter": False})
    assert all(s == 0 for s in signals)


def test_ma_over_valid_handles_nan_prefix_and_all_nan():
    assert all(math.isnan(v) for v in _ma_over_valid([float("nan")] * 5, 2))
    res = _ma_over_valid([float("nan"), float("nan"), 1.0, 2.0, 3.0], 2)
    assert math.isnan(res[0]) and math.isnan(res[1])
    # 有效段 [1,2,3] 的 2 点 MA：[nan, 1.5, 2.5]
    assert math.isnan(res[2])
    assert res[3] == pytest.approx(1.5)
    assert res[4] == pytest.approx(2.5)
