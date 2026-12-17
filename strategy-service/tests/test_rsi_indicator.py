"""RSI 指标对齐 / 无未来函数回归测试。

修复前：
  - calculate_rsi 返回长度 n-1（漏掉首个有效 RSI），索引 i 的值实际用了第 i+1 日涨跌
    → _signal_rsi 在 i 日使用了 i+1 日收盘信息（未来函数），且最后一天永远无法出信号
  - stock_insight_engine 的标量 RSI 把正负 delta 分开取均值（忽略平盘日、窗口错位）
"""

from __future__ import annotations

import pandas as pd
import pytest
from services import indicators
from services.signals.oscillator import _signal_rsi
from services.stock_insight_engine.indicators import calculate_rsi as calculate_scalar_rsi


def test_rsi_length_equals_price_length():
    for n in (0, 10, 15, 30, 50):
        prices = [100.0 + i for i in range(n)]
        assert len(indicators.calculate_rsi(prices, 14)) == n


def test_rsi_no_lookahead_first_value():
    prices = [100.0 - i for i in range(15)] + [200.0]
    rsi = indicators.calculate_rsi(prices, 14)
    assert len(rsi) == 16
    # 前 15 日纯下跌 → 首值 RSI=0，不得混入第 16 日暴涨
    assert rsi[14] == pytest.approx(0.0, abs=1e-9)
    assert rsi[15] > 80
    assert indicators.calculate_rsi(prices[:15], 14)[-1] == pytest.approx(rsi[14])


def test_rsi_wilder_known_values_period_2():
    prices = [10.0, 12.0, 11.0, 13.0, 12.0]
    rsi = indicators.calculate_rsi(prices, 2)
    assert rsi[0] == 50.0 and rsi[1] == 50.0
    assert rsi[2] == pytest.approx(100 - 100 / (1 + 1 / 0.5))
    assert rsi[3] == pytest.approx(100 - 100 / (1 + 1.5 / 0.25))
    assert rsi[4] == pytest.approx(100 - 100 / (1 + 0.75 / 0.625))


def test_rsi_flat_after_valid_window_stays_50():
    assert indicators.calculate_rsi([100.0] * 30, 14)[-1] == pytest.approx(50.0)


def test_signal_rsi_uses_same_day_not_next_day_no_lookahead():
    closes = [100.0] * 15 + [70.0]  # index 15 暴跌
    signals = _signal_rsi(closes, {"period": 14, "oversold": 30, "overbought": 70})
    assert signals[14] == 0, "index14 不得提前使用 index15 的暴跌产生未来函数信号"
    assert signals[15] == 1


def test_stock_insight_scalar_rsi_reuses_canonical_wilder():
    closes = [10.0, 10.0, 11.0, 10.0, 12.0, 11.0, 13.0]
    df = pd.DataFrame({"close": closes})
    expected = indicators.calculate_rsi(closes, 4)[-1]
    assert calculate_scalar_rsi(df, 4) == pytest.approx(expected)
