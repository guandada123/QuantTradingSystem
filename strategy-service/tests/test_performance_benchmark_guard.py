"""无基准数据时 alpha / information_ratio 必须为 0（不得输出虚假指标）。

修复前：engine 在 benchmark_data=[] 时把 bench_nav 填成 [1.0]*n，bench_returns 全 0。
`calc_benchmark_metrics` 只看 min_len > 1 → 仍计算
  alpha = annual_return - (rf + beta*(bench_annual - rf)) = annual_return - rf
  IR    = (annual_return - bench_annual) / tracking_error  （策略波动 / 0 附近的数）
实测 5 日样例：alpha=1.24、IR=5.43 —— 接口把它当"超额收益/信息比率"展示。
"""

from __future__ import annotations

import pytest
from services.backtest_engine_v2 import BacktestConfig, BacktestResult
from services.performance_calc import PerformanceCalculator


def _flat_bench_call(result, daily, rf=0.02):
    perf = PerformanceCalculator(BacktestConfig())
    n = len(daily) + 1
    perf.calc_benchmark_metrics(result, daily, [0.0] * len(daily), [1.0] * n, rf)
    return result


def test_no_benchmark_alpha_and_ir_are_zero():
    r = BacktestResult()
    r.total_return = 0.5
    r.annual_return = 1.2
    _flat_bench_call(r, [0.01, -0.02, 0.01])
    assert r.alpha == 0.0
    assert r.information_ratio == 0.0
    assert r.beta == 0.0
    # 无基准时仍可给出 excess_return（相对 0 基准），但不得编造 alpha
    assert r.benchmark_return == 0.0
    assert r.excess_return == pytest.approx(0.5)


def test_flat_benchmark_with_nonzero_total_return_still_zero_alpha():
    r = BacktestResult()
    r.total_return = -0.3
    r.annual_return = -0.5
    _flat_bench_call(r, [0.01, 0.02, -0.01, 0.03])
    assert r.alpha == 0.0
    assert r.information_ratio == 0.0


def test_real_benchmark_still_produces_alpha_and_ir():
    r = BacktestResult()
    r.total_return = 0.2
    r.annual_return = 0.2
    perf = PerformanceCalculator(BacktestConfig())
    perf.calc_benchmark_metrics(
        r,
        [0.01, 0.005, 0.02, -0.01, 0.015],
        [0.008, 0.004, 0.015, -0.008, 0.012],
        [1.0, 1.008, 1.012, 1.027, 1.019, 1.031],
        0.02,
    )
    assert r.beta > 0
    assert r.alpha != 0.0
    assert r.information_ratio != 0.0
