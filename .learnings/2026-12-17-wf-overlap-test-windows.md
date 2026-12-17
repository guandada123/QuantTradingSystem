# Walk-Forward 测试窗重叠 → overall_test_return 把重叠段重复计入（2026-12-17）

## 现象

`services/report_service/generation.py` 调 `walk_forward` 传：
`train_days=120, test_days=90, step_days=60`（注释写「步长≥测试窗口」但实际 60 < 90）。
步长 < 测试窗 → 相邻测试期重叠 30 天，而 `overall_test_return` 是逐窗收益**连乘**：

```
overall = Π(1 + test_return_k) - 1
```

重叠的 30 天行情被乘了两次。

实测（480 根确定性 K 线，ma-cross，网格 ma_fast×ma_slow）：

| 口径 | 窗口数 | overall_test_return |
|---|---|---|
| step=60 / test=90（现状，重叠） | 5 | -0.1171 |
| step=90 / test=90（不重叠） | 4 | -0.0707 |

`overall` 被放大近 1.7 倍 → 报告 `wf_return`（=overall×100）失真，进而影响
`_wf_is_trustworthy` 第三道闸 `wf_return > 0` 的判定。

## 修复

1. `services/report_service/generation.py`：`step_days=60 → 90`（与 test_days 相等，不重叠；
   730 天窗口下仍可出 4 个窗口，num_windows≥2 门槛不受影响）。
2. `services/backtest_engine_v2/walk_forward.py`：调用方仍可能传 `step_days < test_days`
   → 加**重叠保护**：`overlap = step_days < test_days`；汇总时只取测试期互不重叠
   的子集连乘（每窗标 `overlaps_prev`），返回值新增 `overlaps` / `overall_window_count`。
   不重叠口径下数值与修复前完全一致（零回归）。

## 回归判据（tests/test_backtest_engine_v2.py::TestWalkForwardOverlapGuard）

- `test_overlapping_windows_flagged_and_deduplicated`：overlaps=True、
  overall 等于「非重叠子集」连乘
- `test_non_overlapping_windows_unaffected`：step>=test 时 overlaps=False、
  overall_window_count==num_windows、overall 与旧口径一致
- 全量：1514 passed, 3 skipped

## 影响范围

- 报告服务 `wf_return` 恢复为不重叠复合收益（数值会变，口径修正）
- API `/walk-forward` 显式传重叠参数时同样受保护（返回多两个字段，向后兼容）
