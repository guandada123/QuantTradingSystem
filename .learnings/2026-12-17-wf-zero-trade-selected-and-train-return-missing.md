# Walk-Forward：零成交组合靠 sharpe=0 挤掉真交易组合，且 train_return 从未返回（2026-12-17）

## 现象 A：零成交组合被选为「训练期最优」

`_grid_search` 只按 `result.sharpe_ratio > best_sharpe` 选参数。无任何成交的
参数组合 `total_return=0 → sharpe=0.0`；只要网格里有组合真实交易但亏钱
（sharpe < 0），`0.0 > -1.1` → **选出「不交易」的参数**。

实测（确定性 LCG 行情 400 根，train=126/test=42/step=42，6 窗口）：

| 窗口 | 修复前选中 | 训练 sharpe | 测试收益 | 说明 |
|---|---|---|---|---|
| W1 | ma 10/20 | 0.508 | 0.0 | 唯一有成交的窗口 |
| W2–W6 | **全部是零成交组合** | 0.0 | 0.0 | 选出"不交易" → 样本外恒 0 |

15 个网格组合中 5–8 个为零成交（ma 慢线越长越容易零成交），它们 sharpe=0 排在
所有负 sharpe 真交易组合之前 → 4/6 窗口的 `overall_test_return` 被结构性钉在 0.0、
`overfit_ratio` 退化为 0.0（"样本外无技能"），Walk-Forward 这项检查实质失效。

## 现象 B：`train_return` 从未被引擎返回

`routes_walk_forward.py` 读 `w.get("train_return")` 序列化到 API 与 DB，而
`walk_forward.py` 的 windows 字典从未包含该 key → `round(float(None or 0), 6)`
**恒为 0**。报告/前端永远看不到训练期真实收益。

## 修复（`services/backtest_engine_v2/walk_forward.py`）

- `_grid_search`：同时记录「有成交组合中 best」（`total_trades > 0`）；
  有成交组合存在时取它，全部零成交才回退原 best。
- `walk_forward`：每个窗口追加 `train_result = self._run_single(..., train_data, best_params)`，
  windows 增加 `"train_return": train_result.total_return`。

## 验证

- 修复后同数据 6 窗口：W2–W6 均选出有成交组合（如 10/20 sharpe -1.118、15/20 -0.456），
  `train_return` 有真实值（0.0217 / -0.0211 / -0.0502 …）
- 新增测试：`test_walk_forward_window_has_train_return`、
  `test_grid_search_skips_zero_trade_combinations`（断言选中组合 `total_trades > 0`）
- 全量：1502 passed, 3 skipped

## 影响范围

- Walk-Forward 的 `best_params` / `test_return` / `overall_test_return` /
  `overfit_ratio` 会与修复前不同（此前多数窗口是"不交易"）；这是口径恢复，
  不是漂移
- 报告服务 `_wf_is_trustworthy` / `_is_overfit` 的输入未变（字段名相同）

## 教训

「默认值 0 优于负数」在评估指标上是最典型的假最优：任何按 sharpe 排序的
搜索都要先排除零样本（零成交）组合，或在比较时加 `total_trades > 0` 门。
