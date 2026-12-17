# Walk-Forward 网格全被过滤时返回 -inf → API 输出非法 JSON（2026-12-17）

## 现象

`walk_forward._grid_search`：`best_sharpe = -float("inf")` 初始化，循环里只做
`if result.sharpe_ratio > best_sharpe` 赋值。当 `param_grid` 里**所有组合都被过滤**
（如 `ma_fast>=ma_slow` 全不合法）时循环一次都不执行 → 返回 `best_params={}`、
`best_sharpe=-inf`。

`walk_forward` 把它写进 `windows["train_sharpe"]` → `routes_walk_forward` 的
`round(float(w.get("train_sharpe") or 0), 4)` → `-inf` → `json.dumps` 输出
`-Infinity`（**非标准 JSON**，`strict`/`allow_nan=False` 解析失败）。

实测（300 根数据，`param_grid={"ma_fast":[10],"ma_slow":[10]}`）：

```
windows: 2 windows, train_sharpe: -inf
json.dumps(w) → {"train_sharpe": -Infinity}
json.dumps(w, allow_nan=False) → ValueError: Out of range float values …
```

## 修复

`_grid_search` 循环结束后：

```python
if not math.isfinite(best_sharpe):
    best_sharpe = 0.0
    best_params = {}
```

（同时挡掉 nan/inf；语义 = 「没有合法候选」→ 无最优 sharpe = 0.0。）
新增 `import math`。

## 回归判据（tests/test_backtest_engine_v2.py::TestWalkForwardGridAllFiltered）

- `test_grid_all_filtered_returns_zero_not_inf`：全过滤网格 → `best_params == {}`、
  `best_sharpe == 0.0`、`math.isfinite`
- `test_walk_forward_all_filtered_window_strict_json_safe`：整条 `walk_forward`
  链 `json.dumps(w, allow_nan=False)` 不抛（修复前 ValueError）
- **可证伪已验证**：临时删掉修复块跑这两条 → 2 failed；恢复 → 2 passed
- 全量：1517 passed / 3 skipped

## 影响范围

- API `/api/v1/backtest/walk-forward` 在用户传「全非法网格」时不再产出非法 JSON
- 正常网格（至少一个合法组合）数值不变
