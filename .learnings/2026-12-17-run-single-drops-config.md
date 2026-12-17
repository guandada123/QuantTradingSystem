# `_run_single` 临时引擎漏传 8 个配置 → Walk-Forward 与主引擎口径漂移（2026-12-17）

## 现象

`services/backtest_engine_v2/walk_forward.py::_run_single` 构造 `temp_config` 时只列出
12 个字段（ts_codes/strategies/dates/initial_cash/slippage/commission_rate/stamp_tax/
enable_t1/enable_limit/benchmark/position_size/max_positions），
`BacktestConfig` 另有 8 个字段**回退默认值**：

- `enable_suspend_guard`（默认 True）
- `risk_free_rate`（默认 0.02）
- `regime_filter` / `regime_per_stock` / `regime_ma_fast` / `regime_ma_slow` / `regime_adx_threshold`（默认禁用）
- （`position_size`/`max_positions` 是单股回测有意覆盖，正常）

后果：主引擎开 `regime_filter=True` 跑同数据同参数 → `-0.0313`；
`walk_forward` 内部单窗口临时引擎（丢 regime_filter）→ `-0.1126`。
即 Walk-Forward 的每个窗口都在「与主回测不同的口径」下评估，
`best_params` 与 `test_return` 不可与主回测对比。

## 修复

`_run_single` 补齐 `enable_suspend_guard`、`risk_free_rate` 及 `regime_*` 5 项；
仍保留 position_size=1.0 / max_positions=1 的单股全仓语义。

验证修复后：`_run_single` = 主引擎（同配置 + position_size=1.0, max_positions=1）→ 均 `-0.1126`。

## 回归判据（tests/test_backtest_engine_v2.py::TestRunSingleConfigParity）

`test_run_single_inherits_regime_filter`：regime_filter=True 时 `_run_single` 的
total_return 与「同配置单股全仓主引擎 run()」逐位相等。

## 影响范围

- Walk-Forward（API `/walk-forward`、报告服务 `_select_wf_candidates`）的窗口评估口径
  与主回测对齐；启用 regime_filter / 自定义 risk_free_rate 时数值会变（口径恢复）
