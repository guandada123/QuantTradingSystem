# period<=0 时各指标边界行为不一致，KDJ 直接崩溃（2026-12-17）

## 现象

扫全部指标函数 `period<=0`（参数校验漏网或用户 API 传错周期）时的行为：

| 函数 | period<=0 行为 |
|---|---|
| `calculate_ma` | 返回 `[]`（与输入不等长，违反长度契约） |
| `calculate_volume_ma` | 返回 `[]` |
| `calculate_bollinger` | 返回 3 个空列表 |
| `calculate_kdj` | **抛 ValueError**（`max()` on empty slice：`range(-1, n)` 首轮 `highs[i-(0)+1:i+1]` 切片空） |
| `calculate_adx` | 返回等长全 NaN（正确） |
| `calculate_rsi` | 返回等长 50.0（降级中性，可接受） |
| `calculate_obv` | obv 正常、obv_ma 为空列表 |

KDJ 崩溃最严重（API 传 period=0 直接 500）；其余是不等长（下游按 len(signals)
zip 时静默错位）。

## 修复

- `ma.py` / `volatility.py`：`period <= 0` 返回等长全 NaN（与「短输入」契约一致）
- `momentum.py::_cached_kdj`：`period<=0 or k_smooth<=0 or d_smooth<=0` →
  返回等长全 NaN 三元组（不再进入 `range(period-1, n)`）

## 回归判据（tests/test_indicator_short_inputs.py）

- `test_nonpositive_period_returns_same_length_nan`：period = 0 / -1，
  ma/volume_ma/bollinger/kdj 均返回与输入等长的全 NaN
- `test_kdj_zero_smooth_does_not_crash`：k_smooth=0 / d_smooth=0 不崩溃
- 全量：1510 passed, 3 skipped（正常路径零改动）

## 影响范围

仅 `period<=0` 的非法入参路径（此前要么崩溃要么静默不等长），正常周期数值不变。
