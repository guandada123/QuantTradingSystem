# 回测产物与个股参数的口径策略（A5，2026-12-18）

本文档说明 V2 回测引擎口径版本、旧产物失效判定，以及个股最优参数的来源与复核清单。

## 1. 口径版本字段

- 当前口径：`ENGINE_SEMANTICS_VERSION = "2.1"`（定义于 `strategy-service/services/backtest_semantics.py`），包含：
  - **A2/F1**：`signal[t]` 在下一根可交易 bar 的开盘价成交（停牌/无量顺延、末日信号不成交、开盘涨跌停作废不追单）；
  - **A3/F2**：期末清仓受 T+1 / 停牌零量 / 跌停约束，卖不出则保留持仓并按末日可观测收盘价计量。
- 新回测结果写入 `backtest_results.strategy_version = "2.1"`（`ResultPersistence.build_db_record`）。
- 读取回测结果（`repositories/backtest_repo.py::_result_to_dict`）新增两个只增字段：
  - `is_current_semantics: bool`：仅 `strategy_version == "2.1"` 为 `true`；
  - `invalidated_reason: str | null`：旧版本（`"1.0"`/`"2.0"`/空）为 `legacy_execution_timing_pre_a2_a3`，未知版本为 `unknown_semantics_version`。
- 新生成的日报/周报/月报在 `summary.engine_semantics_version` 写入 `"2.1"`；既有报告无该字段。

## 2. 旧产物处理（只读、不覆盖）

- **不 UPDATE / DELETE** 既有 `backtest_results`（54 行）、`backtest_reports`（97 行）、`walk_forward_results`（0 行）。旧行保持原样，读取时按版本字段动态标记失效。
- 2026-12-18 已导出旧产物只读快照：`.quant-desk/artifacts/backtest-legacy-snapshot-20261218.json`（工作区内，含全表数据与 sha256）。
- 旧结果不得与新口径结果混算比较、不得作为当前策略绩效结论引用；重算/重优化决策见实施计划 5-6 与 Q6。
- 5-6 历史回算（同一份数据上旧/新引擎对照 + 2.1 新基线 + 旧个股参数重优化评估）见
  `docs/backtest-recompute-2026-12-19.md`；重算同样只读，不修改上述旧行。

## 3. 个股最优参数（`stock_vwm_params.json` / `stock_bbr_params.json`）

状态记录于 `strategy-service/services/stock_params_manifest.json`，运行时通过
`services.param_grids.get_stock_params_status()` 读取；`live_pipeline` 报告 `warnings` 会标注
`legacy_unverified`。

**来源追查结论（2026-12-18）**：

- 两份文件仅在 2026-06-19 提交 `616cf6c`（`fix(dashboard): TOP5 审计修复完成`）首次入库；
  仓库历史中没有生成/优化脚本（`optimizer_script: null`），也没有优化窗口、成本模型、
  数据源、样本外记录。
- `stock_vwm_params.json` 22 条，含 `ma_fast/ma_slow/vol_multiplier_buy` 与
  `sharpe/best_return/default_return`；`stock_bbr_params.json` 21 条，仅 `params`，无绩效字段。
- 其口径属于旧引擎（同 bar 收盘成交 + 期末强制清仓），且早于 2026-12 的 RSI/VPB/ADX/ATR 等指标修复。

**复核清单（5-6 之前完成定案）**：

1. 在 `ENGINE_SEMANTICS_VERSION=2.1` 下重跑样本内网格搜索，记录区间、复权口径、成本模型、随机种子与可复现命令。
2. 补滚动前向验证（walk-forward），记录每窗 train/test 区间、参数选择规则与参数稳定性。
3. 新旧参数在同一窗口对比收益、回撤、换手、交易次数与样本外表现，量化解释差异后再决定是否替换。
4. 如替换：更新 `stock_params_manifest.json`（`status=verified`、`semantics_version=2.1`、`sha256`、生成脚本与 commit），并同步更新报告告警逻辑。
5. 在定案前不改写参数文件、不自动重优化；实时信号继续使用现有参数，但报告显式带 `legacy_unverified` 告警。
