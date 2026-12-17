# 无基准数据仍输出 alpha / information_ratio（2026-12-17）

## 现象

`EnhancedBacktestEngine.run(benchmark_data=[])`（如基准抓取失败、或调用方未提供基准）
时 `_calc_benchmark_nav` 返回 `[1.0] * n` → `bench_returns` 全 0。

`PerformanceCalculator.calc_benchmark_metrics` 只判 `min_len > 1`：

```python
result.beta = cov / var_b if var_b > 0 else 0.0         # beta 正确归 0
bench_annual = (bench_nav[-1] ** (252 / len(bench_nav))) - 1.0   # = 0.0
result.alpha = result.annual_return - (rf + beta*(bench_annual - rf))  # = annual_return - rf !
# IR = (annual_return - 0) / tracking_error   # tracking_error 是策略自身的波动，非跟踪误差
```

实测（5 日样例）：`alpha=1.24`、`IR=5.43`、`bench_return=0.0`。
接口 `metrics` 把这些值当「超额收益」「信息比率」返回并入库。

## 修复

`services/performance_calc/benchmark.py::calc_benchmark_metrics`：
`var_b > 0` 才算 alpha 与 IR；`var_b == 0`（基准无波动/无基准）时 beta/alpha/IR 均为 0。
`benchmark_return` / `excess_return` 语义不变。

## 回归判据（tests/test_performance_benchmark_guard.py）

- 无基准（`bench_nav=[1.0]*n`，`bench_returns=[0]*n`）→ alpha=0、IR=0、beta=0，
  `excess_return == total_return`
- 有基准真数据 → beta>0、alpha 非 0、IR 非 0（不误伤）

## 影响范围

- 接口/入库的 `alpha`、`information_ratio`（`information_ratio` 未进 metrics 响应，
  但 `alpha` 在 `_build_response_metrics` 中）；无基准回测此前为虚假非零，现在为 0
- 有基准的回测数值不变（金标 ma-cross/rsi 不涉及）
