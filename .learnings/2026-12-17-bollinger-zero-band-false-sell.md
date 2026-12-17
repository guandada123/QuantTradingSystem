# 布林带零带宽 → 横盘段每根 K 线发 SELL（2026-12-17）

## 现象

`services/signals/oscillator.py::_signal_bollinger`：

```python
if closes[i] >= upper[i] or closes[i] >= middle[i] and rsi_values[i] > rsi_overbought:
    signals[i] = -1
```

价格完全横盘（或停牌回填导致 close 恒定）时 `std = 0` → `upper == middle == lower == close`，
`closes[i] >= upper[i]` 恒真，横盘段每天发 SELL。实测 `[100.0] * 60` 产生 **26 个 -1**
（自 index 34 起连续），而这段价格没有任何波动 —— 「触上轨止盈」没有意义。

## 修复

`_signal_bollinger` 循环内：`if upper[i] - lower[i] <= 0: continue`。
零带宽视为无波动，跳过。

## 回归判据（test_signals.py::TestSignalBollinger::test_zero_width_band_no_signal）

- `[100.0] * 60` → 全 0（修复前 26 个 -1）
- 既有布林/组合/金标用例全部通过（布林策略不在金标里，金标数值不变）

## 影响范围

- 布林策略（bollinger）与组合策略（combo-vwm-bbr，内部调 BBR）在横盘/停牌回填段
  不再产生连续 SELL。

## 教训

边界条件「区间宽度为 0」在指标类判断里必须显式排除：任何 `x <= lower` 或 `x >= upper`
型的判定，在 `lower == upper` 时都可能恒真。
