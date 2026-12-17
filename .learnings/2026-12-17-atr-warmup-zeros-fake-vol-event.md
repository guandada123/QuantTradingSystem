# VBM/VPB 的 ATR 预热期填 0 → 无波动扩张也会判「波动率扩张事件」（2026-12-17）

## 现象

`services/signals/volatility.py` 中 `_signal_vbm` 与 `_signal_vpb` 各自手写 ATR：

```python
atr = [0.0] * n
atr[atr_period] = sum(tr_values[1:atr_period+1]) / atr_period
...
atr_ma = indicators.calculate_ma(atr, vol_lookback)
```

预热期 `atr[:atr_period] = 0.0`，被 `calculate_ma` 平均进窗口 → 前 `atr_period + lookback - 1`
天里 `atr_ma` 被系统性压低（实测 20 日窗口：真值 2.0 被压成 0.35~0.85）。于是
`atr_ok = atr[i] > atr_ma[i]` 在预热期恒真 —— **没有波动扩张也会被判定为
「波动率扩张事件」**，成为 VBM/VPB 开仓依据。

另：两份手写 ATR 实现，口径重复维护。

## 修复

- `services/indicators/volatility.py`：新增共享 `calculate_atr(highs, lows, closes, period=14)`，
  Wilder 均值递推，预热期显式 NaN，短数据（n <= period）返回等长全 NaN。
- `services/indicators/__init__.py`：导出 `calculate_atr`。
- `services/signals/volatility.py`：
  - VBM/VPB 改调 `indicators.calculate_atr`，删除两份手写实现
  - 新增 `_ma_over_valid(series, period)`：NaN 前缀不污染前缀和，仅在有效段上
    求 MA（直接 `calculate_ma(atr)` 会因 NaN 污染得全 NaN）
  - 信号循环增加 `isnan` 守卫（ATR/ATR_MA/量均线/RSI 任一 NaN 即跳过当日）

## 回归判据（tests/test_atr_indicator.py）

- `calculate_atr` 短数据全 NaN；恒幅 ±1、收盘每日 +0.3 → ATR 恒 2.0
- `_ma_over_valid` 输出前 33 位 NaN、33 位起等于 2.0（不再含预热 0）
- 横盘慢涨（无波动扩张）数据：修复前 VBM/VPB 预热期出信号，修复后全 0
- 全量：1495 passed, 3 skipped

## 影响范围

- VBM / VPB 策略在「样本起点附近」的信号：去掉虚假的波动扩张事件（多数为
  SELL 噪声）；金标（ma-cross / rsi）不涉及这两个策略，数值不变
- `calculate_atr` 为新增共享入口，无破坏性变更
