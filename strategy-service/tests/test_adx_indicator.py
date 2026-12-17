"""ADX / DMI 指标修复回归测试（Wilder 平滑口径 + 短数据不越界）。

修复前：
  - n <= period 时 calculate_adx 访问 smooth_tr[period] 抛 IndexError
  - 平滑递推在均值种子上直接加原始 tr/dm（x - x/p + v），非 Wilder 均值递推
  - 首个 ADX 用 dx[period:2p-1]/(p-1)（少一个值、除数错），且跳过 dx[2p-1]
  - market_regime._calc_adx 为独立轻量副本，同样口径错误且用滚动 SMA
"""

from __future__ import annotations

import math

import pytest
from services import indicators


def _sample_ohlc(n: int = 60):
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    px = 100.0
    for i in range(n):
        px += (i % 7 - 3) * 0.4 + 0.25
        closes.append(px)
        highs.append(px + 0.8)
        lows.append(px - 0.8)
    return highs, lows, closes


def test_adx_short_data_returns_nan_without_crash():
    for n in (3, 14, 27):
        res = indicators.calculate_adx([100.0] * n, [99.0] * n, [99.5] * n, 14)
        for arr in res:
            assert len(arr) == n
            assert all(math.isnan(v) for v in arr)


def test_adx_matches_reference_wilder_values():
    highs, lows, closes = _sample_ohlc()
    plus, minus, adx = indicators.calculate_adx(highs, lows, closes, 14)
    assert plus[-1] == pytest.approx(25.02837633770161, rel=1e-12)
    assert minus[-1] == pytest.approx(13.94239321898875, rel=1e-12)
    assert adx[-1] == pytest.approx(33.621388047513086, rel=1e-12)
    assert adx[27] == pytest.approx(33.82985424982943, rel=1e-12)
    assert math.isnan(plus[26]) and math.isnan(adx[26])
    assert not math.isnan(adx[27])


def test_adx_flat_prices_dx_zero():
    n = 40
    highs = [100.0] * n
    lows = [100.0] * n
    closes = [100.0] * n
    plus, minus, adx = indicators.calculate_adx(highs, lows, closes, 14)
    assert plus[-1] == 0.0
    assert minus[-1] == 0.0
    assert adx[-1] == 0.0


def test_market_regime_calc_adx_reuses_wilder_and_zero_for_short():
    from services.market_regime.indicators import _calc_adx

    assert _calc_adx([100.5] * 3, [99.5] * 3, [100.0] * 3, 14) == [0.0, 0.0, 0.0]
    highs, lows, closes = _sample_ohlc()
    assert _calc_adx(highs, lows, closes, 14)[-1] == pytest.approx(33.621388047513086, rel=1e-12)
