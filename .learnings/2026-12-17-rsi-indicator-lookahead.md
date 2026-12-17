# RSI 指标长度少 1 与未来函数（2026-12-17）

## 现象

`services/indicators/momentum.py::calculate_rsi(prices, period)`：

- 返回长度 `len(prices) - 1`（漏掉首个有效 RSI 值）
- 索引 `i`（`i >= period`）的值实际使用了 `gains[i]`（即 `prices[i+1] - prices[i]`）
  → 当日信号读取了次日涨跌（未来函数），且最后一天永远取不到信号
- 下游掩盖：`volatility.py` 曾注释「RSI 返回长度可能比 closes 少 1，补齐 NaN 保持对齐」并补 NaN；
  `VBM` 用 `rsi[i] if i < len(rsi) else 50` 兜底，把最后一天当成 RSI=50
- `stock_insight_engine/indicators.py` 的标量 RSI 则是正/负 delta 分开取均值（忽略平盘日、窗口错位）

## 根因

初始均值（前 `period` 个 delta）算出的首个 RSI 没有 append；循环从 `range(period, len(deltas))` 用 `gains[i]` append 到索引 `period`，整体错位一位。

## 修复判据（回归测试 test_rsi_indicator.py）

- `len(calculate_rsi(prices, period)) == len(prices)`
- 前缀不变性：`calculate_rsi(prices[:i+1])[-1] == calculate_rsi(prices)[i]`（无未来函数）
- Wilder period=2 手算序列 `[10,12,11,13,12]` → `[50,50,66.67,85.71,54.55]`
- `_signal_rsi([100]*15 + [70])`：`signals[14] == 0`（不得提前使用次日暴跌）、`signals[15] == 1`
- 标量 RSI 复用 canonical Wilder 序列最后值

## 影响范围

`rsi` / `bollinger` / `vwm` / `vbm` / `vpb` 策略信号与回测数值按正确当日 RSI 重算；
`test_backtest_golden_master.py` 多策略金标与 `test_signals.py` 中「RSI 输出少 1」断言已同步显式更新（口径修正）。
