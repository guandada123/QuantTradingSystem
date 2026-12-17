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


# ──────────────────── period<=0：等长 NaN，不得崩溃 ────────────────────


def _all_nan(arr):
    return len(arr) > 0 and all(isinstance(v, float) and math.isnan(v) for v in arr)


def test_nonpositive_period_returns_same_length_nan():
    sample = [10.0, 11.0, 12.0, 13.0, 14.0]
    n = len(sample)
    for period in (0, -1):
        assert len(indicators.calculate_ma(sample, period)) == n
        assert _all_nan(indicators.calculate_ma(sample, period))
        assert len(indicators.calculate_volume_ma(sample, period)) == n
        assert _all_nan(indicators.calculate_volume_ma(sample, period))
        for arr in indicators.calculate_bollinger(sample, period):
            assert len(arr) == n
            assert _all_nan(arr)
        for arr in indicators.calculate_kdj(sample, sample, sample, period):
            assert len(arr) == n
            assert _all_nan(arr)


def test_kdj_zero_smooth_does_not_crash():
    sample = [10.0, 11.0, 12.0, 13.0, 14.0]
    for kwargs in (
        {"period": 9, "k_smooth": 0},
        {"period": 9, "k_smooth": 3, "d_smooth": 0},
    ):
        k, d, j = indicators.calculate_kdj(
            sample,
            sample,
            sample,
            kwargs.get("period", 9),
            kwargs.get("k_smooth", 3),
            kwargs.get("d_smooth", 3),
        )
        assert len(k) == len(sample) and _all_nan(k)
