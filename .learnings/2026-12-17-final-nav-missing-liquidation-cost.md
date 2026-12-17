# 期末强制清仓成本未回写最后一日净值（2026-12-17）

## 现象

`EnhancedBacktestEngine.run()` 顺序：`_run_bt_simulation`（每日记净值）→
`_finalize_bt_positions`（最后一日强制清仓）→ `_build_result`。

最后一条 `daily_values` 是在清仓**前**按收盘价市值记录的；清仓产生的滑点、
印花税、佣金已扣现金并写入 `TradeRecord`。结果：

- `total_return` / `max_drawdown` / 年化 / 夏普 → 基于高估的期末净值
- `trades` 里的期末强制卖出 `pnl` 为负，但收益曲线看不见这笔成本
- 现金账（`eng.cash`）与最后一日 `value` 不一致：ma-cross+rsi 金标用例
  相差 55.97 元（`94953.27` vs `95009.25`）

## 修复

`simulation.py` 新增 `_sync_final_nav(date_index, common_dates)`：清仓后以
`cash + 剩余持仓市值` 重算最后一条 `daily_values` 的 `value`/`nav`；
`run()` 在 `_finalize_bt_positions` 之后调用。期末空仓时该函数为 no-op 等价。

## 回归判据（test_backtest_final_nav.py）

- 用例以强制清仓收尾：`equity_curve[-1]["value"] == pytest.approx(eng.cash)`
- `total_return == nav[-1] - 1`
- 期末空仓场景不改变最后值

## 影响范围

- 金标更新：ma-cross+rsi `total_return -0.0499075 → -0.0504673`，
  `max_drawdown 0.058897 → 0.059452`；ma-cross 单策略期末空仓不受影响
- 所有期末仍持仓的回测：期末收益下调（扣真实清仓成本），口径与现金账一致

## 教训

净值序列与交收现金流必须同源同一时点：**清仓动作发生在记账之后** = 期末
收益系统性偏高。判据：`equity_curve[-1].value == cash`（期末空仓时恒等）。
