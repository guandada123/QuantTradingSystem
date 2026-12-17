# OBV 底部背离条件方向写反（2026-12-17）

## 现象

`services/signals/volume.py::_signal_obv` 文档写明：

- BUY 条件 2：价格低位 + OBV 未创新低 → 底部背离（卖压衰竭）

但代码实现为 `at_low and not price_up and not obv_up`：

- `not obv_up` = OBV 近期均值 ≤ 前期均值（OBV 走弱），与「卖压衰竭」相反，
  实际含义是量价同步下跌的继续下探，不是背离。
- 且 `at_low` 使用 2% 容差，低波动横盘中几乎恒真。

## 修复

- 用真正的创新低/新高判定替代 2% 容差：
  - `price_new_low = closes[i] < min(prior_closes)`
  - `price_new_high = closes[i] > max(prior_closes)`
- 背离判定按「OBV 是否创新低/新高」比较前后两个半窗：
  - `obv_no_new_low = min(recent_obv) >= min(prior_obv)`
  - `obv_no_new_high = max(recent_obv) <= max(prior_obv)`
- BUY2 = `price_new_low and not price_up and obv_up and obv_no_new_low`
- SELL1 = `price_new_high and price_up and not obv_up and obv_no_new_high`

## 回归判据（test_signals.py）

- `test_buy_bottom_divergence_obv_not_new_low`：50 日横盘 + 价格震荡走弱创 20 日新低，
  但放量上涨日推动 OBV 抬升未创新低 → 最后一日 `result[-1] == 1`（旧代码为 0）。
- `test_flat_no_signal`：低波动横盘仍保持信号 <5 个，不因新条件产生噪声。
