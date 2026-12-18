"""3-3：lookahead 自动检测与 12 策略适配层回归测试（不联网、无随机）。"""

from __future__ import annotations

import pytest
from services import indicators
from services.lookahead_check import (
    STRATEGY_SERIES_SPECS,
    assert_no_lookahead,
    build_strategy_adapters,
    check_lookahead,
    check_recursive,
    make_dict_adapter,
)

EXPECTED_STRATEGIES = [
    "adx",
    "bollinger",
    "breakout",
    "combo-vwm-bbr",
    "kdj",
    "ma-cross",
    "macd",
    "obv",
    "rsi",
    "vbm",
    "vpb",
    "vwm",
]


def _bars(n: int = 320) -> list[dict]:
    """确定性合成行情：整数 LCG + 三角波，跨平台逐位可复现。

    每 30 根构造一次放量突破日（+4.5%、成交量 6M+），确保 12 个策略都有非零信号，
    避免「全 0 信号让检测形同空跑」。
    """
    out: list[dict] = []
    x, px = 999, 10.0
    for i in range(n):
        x = (1103515245 * x + 12345) % 2147483648
        phase = ((i % 36) - 18) * (0.004 / 18.0)
        trend = 0.0025 if (i // 45) % 2 == 0 else -0.0020
        ret = trend + phase + ((x % 21) - 10) / 4000.0
        hi_mult = 1.006 + (x % 7) / 2000.0
        lo_mult = 0.994 - (x % 5) / 2000.0
        vol = 900_000 + (x % 700_000)
        if i % 30 == 15:
            ret += 0.045
            vol += 6_000_000
            hi_mult = 1.002
        px = max(2.0, px * (1 + ret))
        out.append(
            {
                "trade_date": f"2024{1 + i // 28:02d}{1 + i % 28:02d}",
                "open": px,
                "high": px * hi_mult,
                "low": px * lo_mult,
                "close": px,
                "vol": vol,
            }
        )
    return out


def test_strategy_catalog_has_twelve_strategies():
    assert sorted(STRATEGY_SERIES_SPECS) == EXPECTED_STRATEGIES
    assert len(EXPECTED_STRATEGIES) == 12


@pytest.mark.parametrize("strategy", EXPECTED_STRATEGIES)
def test_dict_adapter_signal_is_causal_and_nonzero(strategy):
    bars = _bars()
    adapter = make_dict_adapter(strategy)
    signals = adapter(bars)
    assert len(signals) == len(bars)
    assert any(s != 0 for s in signals), "test data must exercise this strategy"
    assert check_lookahead(adapter, bars) == []
    assert_no_lookahead(adapter, bars, context=strategy)


@pytest.mark.parametrize("strategy", EXPECTED_STRATEGIES)
def test_series_adapters_match_dict_api_and_are_causal(strategy):
    bars = _bars()
    adapters = build_strategy_adapters()
    assert adapters[strategy](bars) == make_dict_adapter(strategy)(bars)
    assert check_lookahead(adapters[strategy], bars) == []


def test_truncation_detects_length_dependent_leak():
    bars = _bars(80)
    peek = lambda data: [len(data)] * len(data)  # noqa: E731
    violations = check_lookahead(peek, bars)
    assert "truncation_mismatch" in {v["kind"] for v in violations}
    with pytest.raises(AssertionError, match="lookahead detected"):
        assert_no_lookahead(peek, bars, context="length-peeker")


def test_future_perturbation_detects_threshold_peek():
    # 单调上涨序列：末值约 21.9。阈值 50 时完整序列输出全 0（截断也全 0），
    # 但把未来价格 ×3 后末值约 65.7>50 → 前缀输出被未来值改变。
    bars = [
        {
            "trade_date": f"2024{1 + i // 28:02d}{1 + i % 28:02d}",
            "open": 10.0 + i * 0.1,
            "high": 10.5 + i * 0.1,
            "low": 9.5 + i * 0.1,
            "close": 10.0 + i * 0.1,
            "vol": 1_000_000,
        }
        for i in range(120)
    ]
    peek = lambda data: [1 if data[-1]["close"] > 50 else 0 for _ in data]  # noqa: E731
    violations = check_lookahead(peek, bars)
    kinds = {v["kind"] for v in violations}
    assert "future_perturbation_mismatch" in kinds
    assert "truncation_mismatch" not in kinds


def test_full_length_mismatch_is_reported():
    bars = _bars(80)
    short = lambda data: [0] * (len(data) - 1)  # noqa: E731
    violations = check_lookahead(short, bars)
    assert "full_length_mismatch" in {v["kind"] for v in violations}


def test_check_recursive_passes_for_real_rsi_and_running_mean():
    closes = [b["close"] for b in _bars()]
    assert check_recursive(lambda values: list(indicators.calculate_rsi(values, 14)), closes) == []

    def running_mean(values: list[float]) -> list[float]:
        total = 0.0
        out: list[float] = []
        for i, value in enumerate(values):
            total += value
            out.append(total / (i + 1))
        return out

    assert check_recursive(running_mean, closes) == []


def test_check_recursive_detects_peeking_and_length_mismatch():
    closes = [b["close"] for b in _bars()]
    violations = check_recursive(lambda values: [max(values)] * len(values), closes)
    kinds = {v["kind"] for v in violations}
    assert "recursive_truncation_mismatch" in kinds
    assert "recursive_future_perturbation_mismatch" in kinds

    short = check_recursive(lambda values: [0.0] * (len(values) - 1), closes)
    assert "full_length_mismatch" in {v["kind"] for v in short}
