# RSI 信号首个有效日拿「占位 50.0」当前值比较 → 假交叉（2026-12-17）

## 现象

`services/signals/oscillator.py::_signal_rsi`：

```python
for i in range(period, min(n, len(rsi_values))):
    if rsi_values[i] < oversold and rsi_values[i - 1] >= oversold:   # 下穿 → BUY
```

`calculate_rsi` 的 `rsi[:period]` 是 **50.0 占位**（预热填充），首个真实 RSI 在
`index=period`。循环却从 `period` 起 → `i=period` 时 `rsi[i-1] = rsi[period-1] = 50.0`
（占位，不是真实 RSI）被当作「前值」参与交叉比较：

- 连跌 14 天后 `rsi[14] = 0.0` → `0 < 30 且 50 >= 30` → **index 14 直接发 BUY**
- 连涨 14 天后 `rsi[14] = 100.0` → 同理 **index 14 发 SELL**

实测（`[100-i for i in range(15)] + [50.0]`）：修复前 `signals[14] = 1`；
上涨版本 `signals[14] = -1`。

同族函数口径对照：`_signal_kdj` 从 `period + k_smooth` 起、`_signal_macd` 从
`slow + signal` 起 —— 都跳过了预热区，只有 `_signal_rsi` 从 `period` 起。

## 修复

`_signal_rsi` 循环起点 `range(period, ...)` → `range(period + 1, ...)`：
比较的两侧（`rsi[i]` 与 `rsi[i-1]`，i>=period+1）都是真实 RSI。

连带修正 3 条被旧逻辑绑定的测试数据（`TestSignalRsi`）：
- `test_buy_oversold_cross` / `test_sell_overbought_cross` / `test_custom_params`
  原用单调涨跌（RSI 第 15 根起恒 0 或 100，永远不再穿越，只靠占位 50 的假交叉通过）
  → 改为「先涨后跌 / 先跌后涨」的真实穿越数据

## 回归判据（test_signals.py::TestSignalRsi::test_first_valid_rsi_day_does_not_emit_false_cross）

- 连跌 14 天：`signals[14] == 0`（修复前 1）
- 连涨 14 天：`signals[14] == 0`（修复前 -1）
- **可证伪已验证**：临时还原循环起点跑该用例 → FAILED；恢复 → 9 passed
- 全量：1520 passed / 3 skipped（金标 ma-cross/rsi 数据在 index 14 无信号 → 数值不变）

## 影响范围

- `rsi` 策略：预热刚结束那一天的假买卖信号消失（每段数据最多各 1 个）；其余不变
- 金标 `["ma-cross","rsi"]` 数值不变（该行情数据 index14 RSI 未越界）
