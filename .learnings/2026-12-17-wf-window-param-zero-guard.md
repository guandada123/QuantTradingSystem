# Walk-Forward 窗口参数无范围校验 → step_days=0 除零 / 负值 IndexError（2026-12-17）

## 现象

`WalkForwardRequest`（`api/backtest_v2/schemas.py`）三个窗口参数无任何范围约束：

```python
train_days: int = Field(default=126, description="训练期天数")
test_days: int = Field(default=42, description="测试期天数")
step_days: int = Field(default=42, description="滑动步长")
```

Pydantic 接受 `step_days=0` 与 `step_days=-42`：

| 输入 | 结果 |
|---|---|
| `step_days=0` | `walk_forward` 中 `max_windows = (total_len - train_days) // step_days` → **ZeroDivisionError** |
| `step_days=-42` | `while offset + train + test <= total_len` 恒真，`offset -= 42` → 负数切片 → **IndexError**（或死循环） |

API 层 `except Exception` 只回笼统「Walk-Forward执行失败，请检查数据源或参数」。

## 修复（两层）

1. `api/backtest_v2/schemas.py::WalkForwardRequest`：三字段加 `gt=0`
   → Pydantic 在入站即拒（422 语义的 `success:false` + 明确校验消息）。
2. `services/backtest_engine_v2/walk_forward.py::walk_forward` 开头兜底
   （直接调引擎不经 Pydantic 的调用方）：
   ```python
   if train_days <= 0 or test_days <= 0 or step_days <= 0:
       logger.warning("BacktestEngine: Walk-Forward 参数非法", ...)
       return {"error": "窗口参数必须为正整数（train_days/test_days/step_days）", "windows": []}
   ```

## 回归判据（tests/test_backtest_engine_v2.py::TestWalkForwardWindowParamGuard）

- `test_invalid_window_params_return_error_dict`：train/test/step 取 0 或负 → 返回 error 且 windows=[]
- `test_pydantic_rejects_nonpositive_window_params`：6 个组合（3 字段 × 0/-1）全被 Pydantic 拒
- 全量：1519 passed / 3 skipped

## 影响范围

- API `POST /api/v1/backtest/walk-forward` 传 0/负窗口参数不再 500 或死循环
- 合法参数（正整数）数值不变
