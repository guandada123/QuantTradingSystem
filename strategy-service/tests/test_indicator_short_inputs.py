"""均线/布林带短输入契约测试：输出长度必须等于输入长度（全 NaN）。"""

from __future__ import annotations

import math

from services import indicators


def test_ma_short_input_returns_nan_of_same_length():
    assert indicators.calculate_ma([], 5) == []
    res = indicators.calculate_ma([1.0, 2.0], 5)
    assert len(res) == 2
    assert all(math.isnan(v) for v in res)


def test_volume_ma_short_input_returns_nan_of_same_length():
    assert indicators.calculate_volume_ma([], 20) == []
    res = indicators.calculate_volume_ma([1.0, 2.0, 3.0], 20)
    assert len(res) == 3
    assert all(math.isnan(v) for v in res)


def test_bollinger_short_input_returns_nan_of_same_length():
    mid, up, low = indicators.calculate_bollinger([], 20)
    assert mid == [] and up == [] and low == []
    mid, up, low = indicators.calculate_bollinger([1.0, 2.0], 20)
    for arr in (mid, up, low):
        assert len(arr) == 2
        assert all(math.isnan(v) for v in arr)
