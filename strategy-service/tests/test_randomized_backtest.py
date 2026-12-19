"""4-4：随机化回测（随机标的×随机起止窗口 → 稳健性区间）测试。"""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from services.randomized_backtest import (
    run_randomized_backtest,
    sample_random_windows,
)


def _trading_dates(n: int, start: date = date(2024, 1, 2)) -> list[str]:
    out: list[str] = []
    day = start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.strftime("%Y%m%d"))
        day += timedelta(days=1)
    return out


def _bars(n: int) -> list[dict]:
    dates = _trading_dates(n)
    bars = []
    for idx, day in enumerate(dates):
        close = 100.0 + idx * 0.2 + (2.0 if idx % 7 == 0 else 0.0)
        bars.append(
            {
                "trade_date": day,
                "open": close,
                "high": round(close * 1.01, 2),
                "low": round(close * 0.99, 2),
                "close": close,
                "vol": 1_000_000,
            }
        )
    return bars


def test_sample_random_windows_deterministic_unique_and_bounded():
    dates = [f"D{i:03d}" for i in range(10)]
    a = sample_random_windows(dates, window_bars=4, n_samples=3, seed=42)
    b = sample_random_windows(dates, window_bars=4, n_samples=3, seed=42)
    c = sample_random_windows(dates, window_bars=4, n_samples=3, seed=7)
    assert a == b
    assert a != c
    assert len(a) == 3
    assert len({w["start_idx"] for w in a}) == 3
    for window in a:
        assert window["end_idx"] - window["start_idx"] == 3
        assert window["start_date"] == dates[window["start_idx"]]
        assert window["end_date"] == dates[window["end_idx"]]
        assert window["window_bars"] == 4

    capped = sample_random_windows(dates, window_bars=4, n_samples=100, seed=1)
    assert len(capped) == 7  # 10-4+1 个可能窗口全被覆盖且不重复
    assert len({w["start_idx"] for w in capped}) == 7

    assert sample_random_windows(dates, window_bars=11, n_samples=3, seed=1) == []
    assert sample_random_windows(dates, window_bars=4, n_samples=0, seed=1) == []
    assert sample_random_windows(dates, window_bars=0, n_samples=3, seed=1) == []


def test_run_randomized_backtest_with_stub_runner_and_percentiles():
    data = {
        "000001.SZ": _bars(20),
        "600519.SH": _bars(12),
        "000002.SZ": _bars(3),  # 不足窗口，不应进入抽样池
    }
    returns = iter([0.10, -0.05, 0.02, 0.04])
    calls: list[tuple] = []

    def stub_runner(code, strategy, window, initial_cash):
        calls.append((code, strategy, len(window), initial_cash))
        assert len(window) == 5
        return {
            "total_return": next(returns),
            "max_drawdown": 0.03,
            "win_rate": 0.5,
            "total_trades": 2,
        }

    report = run_randomized_backtest(
        data,
        ["ma-cross"],
        n_samples=4,
        window_bars=5,
        seed=42,
        initial_cash=50000.0,
        runner=stub_runner,
    )
    assert report["n_samples"] == 4 == len(report["samples"])
    assert report["universe"]["codes_total"] == 3
    assert report["universe"]["codes_eligible"] == 2
    assert all(call[0] in ("000001.SZ", "600519.SH") for call in calls)
    assert all(call[2] == 5 and call[3] == 50000.0 for call in calls)
    assert len(calls) == 4
    sample = report["samples"][0]
    assert sample["strategy"] == "ma-cross"
    assert sample["start_date"] <= sample["end_date"]
    assert "walk-forward" in report["note"]

    summary = report["summary"]["ma-cross"]
    assert summary["n"] == 4
    assert summary["min_total_return"] == -0.05
    assert summary["max_total_return"] == 0.10
    assert summary["mean_total_return"] == pytest.approx(0.0275)
    assert summary["median_total_return"] == pytest.approx(0.03)
    assert summary["p05_total_return"] == pytest.approx(-0.0395)
    assert summary["p95_total_return"] == pytest.approx(0.091)
    assert summary["positive_rate"] == 0.75
    std = math.sqrt(sum((x - 0.0275) ** 2 for x in (0.10, -0.05, 0.02, 0.04)) / 4)
    assert summary["std_total_return"] == pytest.approx(std, abs=1e-6)
    assert summary["mean_max_drawdown"] == pytest.approx(0.03)
    assert summary["mean_total_trades"] == pytest.approx(2.0)


def test_run_randomized_backtest_multiple_strategies_and_empty_inputs():
    data = {"000001.SZ": _bars(15)}
    seen = []

    def stub_runner(code, strategy, window, initial_cash):
        seen.append(strategy)
        return {"total_return": 0.01 if strategy == "a" else -0.01, "total_trades": 1}

    report = run_randomized_backtest(
        data, ["a", "b"], n_samples=2, window_bars=5, seed=1, runner=stub_runner
    )
    assert report["n_samples"] == 2
    assert len(report["samples"]) == 4
    assert seen.count("a") == 2 and seen.count("b") == 2
    assert report["summary"]["a"]["n"] == 2
    assert report["summary"]["a"]["mean_total_return"] == pytest.approx(0.01)
    assert report["summary"]["b"]["mean_total_return"] == pytest.approx(-0.01)

    empty = run_randomized_backtest({}, ["a"], n_samples=3, window_bars=5)
    assert empty["n_samples"] == 0
    assert empty["samples"] == []
    assert empty["summary"] == {}
    assert empty["universe"]["codes_eligible"] == 0

    no_strategy = run_randomized_backtest(data, [], n_samples=3, window_bars=5)
    assert no_strategy["n_samples"] == 0
    too_big = run_randomized_backtest(data, ["a"], n_samples=3, window_bars=99)
    assert too_big["samples"] == []


def test_default_runner_uses_real_engine_on_random_windows():
    data = {"000001.SZ": _bars(80), "600519.SH": _bars(80)}
    report = run_randomized_backtest(
        data,
        ["ma-cross"],
        n_samples=2,
        window_bars=40,
        seed=42,
    )
    assert report["n_samples"] == 2
    assert len(report["samples"]) == 2
    for sample in report["samples"]:
        assert sample["ts_code"] in ("000001.SZ", "600519.SH")
        assert isinstance(sample["total_return"], float)
        assert sample["max_drawdown"] >= 0.0
        assert sample["total_trades"] >= 0
    summary = report["summary"]["ma-cross"]
    assert summary["n"] == 2
    assert summary["p05_total_return"] <= summary["median_total_return"]
    assert summary["median_total_return"] <= summary["p95_total_return"]
    assert summary["min_total_return"] <= summary["max_total_return"]
