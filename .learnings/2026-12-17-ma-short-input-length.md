# 短输入时 MA/Bollinger 返回长度大于输入（2026-12-17）

## 现象

`services/indicators/ma.py` / `volatility.py`：

- `calculate_ma([], 5)` 返回长度 4 的 NaN 列表（`[nan] * (period-1)` 不受输入长度约束）；
- `calculate_ma([1,2], 5)` 返回长度 4（比输入 2 还长）；
- `calculate_volume_ma`、`calculate_bollinger` 有同样问题（空输入返回 19 个 NaN）。

调用方一般用 `min(len(closes), len(ma))` 或按索引访问，暂未触发越界，但违反
「输出与输入等长，前 period-1 位 NaN」契约；任何按输出迭代/zip 的新调用都会被错位污染。

## 修复

- 三个函数在 `n < period` 时直接返回长度为 `n` 的全 NaN 列表/三元组。
- 正常 `n >= period` 的输出逐位不变。

## 回归判据（test_indicator_short_inputs.py + test_backtest_engine_v2.py）

- `calculate_ma([],5) == []`；`calculate_ma([1,2],5)` 长度 2 全 NaN
- `calculate_volume_ma` 同理；`calculate_bollinger([],20)` 三个空列表，短输入长度为 n 全 NaN
