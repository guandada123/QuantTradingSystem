# VPB 持仓退出条件1「跌破前N日最低价」用含当日窗口 → 数学上不可达（2026-12-17）

## 现象

`services/signals/volatility.py::_signal_vpb`（持仓退出判定，第 244 行）：

```python
# 条件1: 跌破前N日最低价（趋势反转）
if closes[i] <= range_low_vals[i]:
    signals[i] = -1
```

`range_low_vals[i]` 是**含当日**的 rolling window 最低价 `min(lows[i-p+1 : i+1])`。
而任何 K 线都有 `lows[i] <= closes[i]`，所以当日窗口最低 ≤ `lows[i]` ≤ `closes[i]`，
`closes[i] <= 窗口最低` 需要 `closes[i] == lows[i]` **且** 当日创窗口新低 ——
实测 3960 根随机 K 线 **0 次命中**（改用前一日窗口后 246 次）。

同函数底部「SELL: 跌破前N日最低价」早已用前一日窗口 `range_low_vals[i-1]`
（注释写「排除当前K线自身拉低窗口的情况」），两处口径不一致。

## 修复

条件1 改为与本函数底部同口径：

```python
prev_window_low = range_low_vals[i - 1] if i > 0 else 0.0
if closes[i] < prev_window_low * 0.999:   # 同款 0.1% 容差
```

## 回归判据（tests/test_signals.py::TestSignalVpb::test_held_position_break_prev_window_low_exits）

- 隔离场景：把 trailing_stop / take_profit / ATR / max_hold / rsi 退出全部放宽到不触发，
  只留条件1 可发 `-1`
- 修复后 `sig[41]==1`（入场）→ `sig[42]==-1`（跌破前日窗口低点）
- **可证伪已验证**：临时还原旧代码跑该用例 → FAILED；恢复后 PASSED
  （第一版用例不隔离，其他退出先触发了 -1，修复前也通过 → 已废弃重写）

## 影响范围

- VPB 策略持仓退出：修复前条件1 形同虚设（跌破区间低点只能靠 trailing/ATR 等其他
  退出兜底）；修复后跌破前日窗口低点即退出。VPB 信号数会增加卖出类事件
- 金标（ma-cross / rsi）不涉及 VPB，数值不变；strategy 全量 1515 passed / 3 skipped
