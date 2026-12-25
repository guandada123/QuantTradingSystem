# 历史回测批量重算：旧口径 vs 2.1 口径（5-6，2026-12-19）

**性质：** 只读重算与对照报告；不写 DB，不覆盖旧 `backtest_results`(54 行) /
`backtest_reports`(97 行) / `walk_forward_results`(0 行)（旧产物保档，见
`docs/backtest-artifact-policy.md`）。
**口径提示：** 本文量化的是「口径修复前 vs 修复后」的机械差异，**不是盈利承诺**；
不得把单策略或单标的的差异外推为「策略盈利/必亏」结论。

## 1. 方法与范围

- **数据：** 本地 `quant_trading.daily_quote`（只读 SELECT），4 只代表标的
  （`000001.SZ`、`600519.SH`、`300750.SZ`、`002049.SZ`）× 484 根日线，
  窗口 `2023-01-01..2024-12-31`。（该表 2025 年只有 5 个代码有行，故窗口避开 2025。）
- **策略：** 12 个策略均用**默认参数**（`ma-cross` / `breakout` / `rsi` / `macd` /
  `kdj` / `vwm` / `bollinger` / `adx` / `obv` / `vbm` / `vpb` / `combo-vwm-bbr`），
  传入 `strategy_params={策略: {}}` 使引擎**不注入**个股参数（A5 的
  `stock_*_params.json` 另见第 5 节评估）。
- **成本与资金：** `slippage=0.001`、`commission_rate=0.00025`、`stamp_tax=0.001`；
  初始资金 `1,000,000`（A 股 1 手=100 股，600519.SH 1 手约 17 万，10 万本金无法成交；
  收益率按比例计算，资金规模只影响能否买满 1 手）。
- **引擎版本对照（同一份 bars、同一 `.venv` 解释器）：**
  - `fe1aff5`（#132 合并点，**指标修复前**：尚未含 #133–#151 的 ADX/OBV/ATR/BBR/KDJ/VPB/RSI/
    期末清仓成本回写等修复）；
  - `0000db7`（#151 后，**指标修复后、A2/A3 前**，即计划基线的生产 HEAD）；
  - 当前 `main` = `ENGINE_SEMANTICS_VERSION=2.1`（含 A2/F1 次可交易 bar 开盘价成交、
    A3/F2 期末清仓约束 + #133–#151 指标修复）。
  - 两个旧版本通过 `git archive <rev> strategy-service` 提取到临时目录，在**隔离子进程**
    中用同一份 bars 运行（不 checkout、不改工作树），结果 JSON 再回到主进程对比。
- **只读：** 两个脚本内无写 SQL（无 INSERT/UPDATE/DELETE、无 commit）；测试断言校验。

## 2. 结果总览

- 48 格（4 标的 × 12 策略）全部有数据、全部产生成交（48/48）。
- 当前 2.1 基线：48 格中 **18 格正收益**，平均 `total_return = -0.027233`
  （样本内机械重算，不代表未来）。

| 对比 | 可比格 | 收益变化格 | 成交笔数变化格 | 平均 \|Δ收益\| |
|---|---|---|---|---|
| `fe1aff5` → 2.1（全部修复） | 48 | 48 | 13 | 0.0191 |
| `0000db7` → 2.1（仅 A2/A3 段） | 48 | 48 | 5 | 0.013627 |

### 2.1 按策略汇总（分段归因，均为可观测差异）

「指标修复段」= `fe1aff5`→`0000db7` 的差（= fe1aff5→2.1 减去 0000db7→2.1）；
「A2/A3 段」= `0000db7`→2.1 的差（成交时点/期末约束）。

| 策略 | 2.1 新基线平均收益 | 正收益格 | 指标修复段 Δ收益 | A2/A3 段 Δ收益 | 指标修复段 Δtrades | A2/A3 段 Δtrades | 2.1 总 trades |
|---|---|---|---|---|---|---|---|
| ma-cross | -0.050318 | 1/4 | -0.000329 | 0.002994 | 0 | 1 | 61 |
| breakout | -0.042674 | 1/4 | -0.000404 | -0.035219 | 0 | 0 | 29 |
| rsi | 0.000555 | 3/4 | 0.0 | 0.009542 | 0 | 0 | 8 |
| macd | -0.043621 | 0/4 | -0.000168 | -0.017596 | 0 | 1 | 71 |
| kdj | -0.007646 | 3/4 | -0.000589 | -0.006056 | 0 | 0 | 33 |
| vwm | -0.054431 | 1/4 | -0.000327 | -0.002054 | 0 | -1 | 26 |
| bollinger | -0.020522 | 3/4 | 0.0 | 0.000189 | 0 | 0 | 15 |
| adx | -0.097811 | 0/4 | -0.009683 | 0.002672 | -4 | 0 | 16 |
| obv | -0.044275 | 0/4 | 0.037619 | 0.000596 | -49 | 0 | 44 |
| vbm | 0.048506 | 3/4 | 0.001309 | 0.015653 | -1 | 1 | 37 |
| vpb | 0.036635 | 2/4 | 0.0 | 0.021705 | 0 | 0 | 12 |
| combo-vwm-bbr | -0.05119 | 1/4 | -0.000328 | -0.001393 | 0 | -1 | 27 |

### 2.2 怎么解释这些差异（只陈述可观测的部分）

- **指标修复段（#133–#151）：**
  - `obv`：成交笔数合计 **-49**、平均收益 **+3.76pp** —— 旧 `obv` 底部背离方向反了
    （#135），产生大量假信号；修复后信号大幅减少。
  - `adx`：**-4 笔**、平均收益 **-0.97pp** —— ADX Wilder 平滑/首值口径修复（#133）。
  - `vbm`：**-1 笔**、+0.13pp —— VBM/VPB 共享 ATR + 预热期不再填 0（#139）。
  - `ma-cross` / `macd` / `vwm` / `combo-vwm-bbr` / `kdj`：小幅（< 0.07pp）；
    `ma-cross` 的 -0.000329 与期末清仓成本回写最后一日净值（#138）一致。
  - `rsi` / `vpb` / `bollinger` 的指标修复段 Δ收益为 0：
    #150（RSI 首个有效日）、#147（VPB 退出条件 1 用前一日窗口最低）、
    #140（布林零带宽）在这 4 标的的 2023–2024 窗口内**未触发**，不等于修复无效。
- **A2/A3 段（`0000db7` → 2.1）：**
  - 23/48 格为「成交日期整体后移（每笔成交日均晚于旧日期）、笔数不变」（A2/F1：`signal[t]` →
    下一根可交易 bar 开盘价成交）；20 格同笔数但日期并非整体后移（部分成交日提前/不变）；
    5 格笔数变化（可执行价/涨跌停/停牌/末日约束）。
  - `breakout` 平均收益 **-3.52pp**、`macd` **-1.76pp**：旧口径假设能用**信号日收盘价**
    成交——该收盘价在信号产生时尚未发生（前视）。修复后买点推到下一根 bar 开盘，
    突破类策略在真实数据上不再享受当日收盘前的涨幅。`vpb` +2.17pp、`vbm` +1.57pp、
    `rsi` +0.95pp 为同段反向变化，同样来自成交价改为次 bar 开盘。
  - 这些方向与幅度不可外推为「策略变好/变差」的结论：它们只是把成交价换成了
    信号可得之后的第一个真实开盘价后，同一段历史数据上的机械结果。
- **每格 explanation**（成交日期是否整体后移、笔数变化、总收益差）在
  `.quant-desk/artifacts/backtest-recompute-20261219.json` 的 `items[].explanation` 中。

### 2.3 金标与修复对应

| 修复（PR） | 维度 | 本次重算观测 |
|---|---|---|
| A2 #156 `signal[t]` → 次 bar 开盘成交 | `MA_CROSS_GOLDEN`（合成金标，显式更新）：`total_return -0.00285796 → -0.00284479`、`profit_factor 0.48553 → 0.20952`，3 笔成交日期整体后移 1 个交易日；多策略金标 `total_return -0.05046725 → -0.04928262`、`max_drawdown 0.059452 → 0.058875` | 23/48 格成交日期整体后移、5 格笔数变化（见 2.2） |
| A3 #157 期末清仓受 T+1/停牌/跌停约束 | 新增最终约束用例，金标未改（合成数据未触发） | 48 格期末净值按 2.1 口径重算 |
| #133 ADX Wilder 平滑/首值 | adx | 指标段 -4 笔、-0.97pp |
| #135 OBV 底部背离方向 + #134 买入佣金入回合盈亏 | obv（+ 所有策略的 win_rate/profit_factor 口径） | 指标段 -49 笔、+3.76pp；`win_rate`/`profit_factor` 见 JSON |
| #138 期末强制清仓成本回写净值 | 所有策略 | ma-cross 指标段 -0.03pp 等 |
| #139 VBM/VPB 共享 ATR + 预热期不填 0 | vbm / vpb | vbm 指标段 -1 笔 |
| #140 布林零带宽不发 SELL | bollinger | 本窗口 Δ=0（未触发） |
| #145 指标 period<=0 返回等长 NaN | kdj 等 | 本窗口未传入非法 period（Δ≈-0.06pp 来自其它修复） |
| #147 VPB 退出条件 1 用前一日窗口最低 | vpb | 本窗口指标段 Δ=0（未触发） |
| #150 RSI 首个有效日不再用占位 50 比较 | rsi | 本窗口指标段 Δ=0（未触发） |

> 金标 `MA_CROSS_GOLDEN` 旧值取自 A2 提交 `10d69ae` 对
> `strategy-service/tests/test_backtest_golden_master.py` 的显式 diff；当前金标以仓库文件为准。

## 3. 新基线记录（2.1，仅作回归参照）

- 口径：`ENGINE_SEMANTICS_VERSION=2.1`、默认参数、上述 4 标的与窗口、默认成本。
- 2.1 平均 `total_return = -0.027233`；18/48 格正收益；总成交 379 笔。
- 按策略平均收益/平均 Sharpe/平均回撤/总 trades 见 `backtest-recompute-20261219.json`
  的 `summary.current_baseline.by_strategy`（本文件 2.1 表与上方一致）。

**用途：** 后续修改若改变这些数字，需说明是口径修复还是实现漂移；**不是收益预期**。

## 4. 旧个股参数重优化评估（5-6 / A5 复核清单）

`strategy-service/services/stock_vwm_params.json`（22 只）与 `stock_bbr_params.json`
（21 只）的旧参数在 2.1 语义下的评估（受限网格：vwm 48 组、bollinger 81 组；
**train = 2023 全年选参，test = 2024 全年样本外**；选择指标 = 总收益）：

| 策略 | 评估只数 | 跳过 | 平均 test 旧参数 | 平均 test 默认 | 平均 test 寻优 | 寻优胜旧(train) | 寻优胜旧(test) | verdict |
|---|---|---|---|---|---|---|---|---|
| vwm | 21 | 1（688981.SH 无数据） | 0.011441 | 0.009948 | 0.022504 | 20/21 | 13/21 | `reopt_candidate_needs_manual_review` |
| bollinger | 20 | 1（688981.SH 无数据） | 0.011022 | 0.010508 | 0.013633 | 20/20 | 8/20 | `in_sample_gain_fails_out_of_sample_do_not_replace` |

- 旧参数样本内（2023）跑赢策略默认参数的只数：vwm 7/21、bollinger 7/20；
  网格寻优在训练窗胜旧参数 20/21、20/20 —— 旧参数在 2.1 语义下多数不如默认或重寻优。
- **vwm**：重寻优在 2024 样本外仍有 13/21 胜旧参数、平均 test 收益 2.25% vs 1.14%
  → 列为「候选，需人工复核」，**不是**可直接替换的结论（单折、仅 1 年样本外）。
- **bollinger**：训练窗全胜但样本外只有 8/20 胜旧参数（平均 1.36% vs 1.10%）
  → 样本内提升未在样本外保留 → 不替换。
- **`no_auto_replace = true`**：本评估**不修改**参数文件与 `stock_params_manifest.json`
  （A5 manifest 仍为 `legacy_unverified`）；是否替换需人工复核并另开 PR。

## 5. 限制与未做

- `daily_quote` 2025 年仅 5 个代码有行，未纳入 2025；未做滚动多折 walk-forward
  （重优化评估只有 2023→2024 单折）。
- 仅 4 只代表标的与默认参数；`combo-vwm-bbr` 在本对比中不注入个股参数
  （与 `live_pipeline` 使用 `stock_*_params.json` 生成信号不同）。
- 旧 DB 54 行 `backtest_results` 的数据源是 2026-06/12 外部抓取（不可复现），
  本报告**不与其混算**；旧行保持只读归档（A5），读取侧仍按版本字段标
  `legacy_execution_timing_pre_a2_a3`。
- `daily_quote` 价格序列按原样使用（未做额外复权处理）；除权除息日可能造成价格跳空。
- 结论仅描述修复前后机械差异，不构成盈利承诺；「旧参数样本外胜率 13/21」等数字
  也只是这一段历史样本的观测。

## 6. 复现

```bash
# 同数据双引擎对比（旧 rev 可多次给出）=本报告主表
python strategy-service/scripts/recompute_backtest_baseline.py --bars-json bars_4.json \
  --legacy-rev fe1aff5 --legacy-rev 0000db7 \
  --output backtest-recompute.json --markdown-output backtest-recompute.md

# 容器内只读连 PG（已验证与 bars-json 逐字段一致；容器内无 git，故 --from-db 不跑 legacy）
docker exec quant-strategy sh -c 'cd /app && python scripts/recompute_backtest_baseline.py --from-db'

# 旧个股参数重优化评估
python strategy-service/scripts/evaluate_stock_params_reopt.py --bars-json bars_21.json \
  --output stock-params-reopt.json --markdown-output stock-params-reopt.md
docker exec quant-strategy sh -c 'cd /app && python scripts/evaluate_stock_params_reopt.py --from-db'
```

- 脚本：`strategy-service/scripts/recompute_backtest_baseline.py`、
  `strategy-service/scripts/evaluate_stock_params_reopt.py`
- 测试：`strategy-service/tests/test_recompute_backtest_baseline.py`（8 条）、
  `strategy-service/tests/test_stock_params_reopt.py`（6 条）
- 工作区产物：`.quant-desk/artifacts/backtest-recompute-20261219.json`（含每格
  `legacy/current/deltas/explanation`）、`backtest-recompute-20261219.md`、
  `stock-params-reopt-20261219.json`、`stock-params-reopt-20261219.md`
- 验证：`--from-db` 在 `quant-strategy` 容器内全量实跑，与本地 `--bars-json`
  48 格结果逐字段一致（mismatch=0）；重优化评估两边 summary 完全一致。

## 7. 2026-12-25 补记：2025 数据回补后窗口扩至 2023–2025

12-21 已用 Claw `qts_daily_backfill.py` 回补 2025 年 `daily_quote`（1,105,681 行 / 4,613 只）。
本文第 1 节「2025 年只有 5 个代码有行」的前提已不成立，2026-12-25 用同一脚本、同一 4 标的 × 12 策略、
同一默认参数与成本口径，把窗口从 `2023-01-01..2024-12-31` 扩到 **`2023-01-01..2025-12-31`**
（727 根日线 / 标的，原 484 根），并重跑旧 rev 对比：

```bash
python strategy-service/scripts/recompute_backtest_baseline.py --bars-json bars_2025.json \
  --legacy-rev fe1aff5 --legacy-rev 0000db7 \
  --start-date 20230101 --end-date 20251231 \
  --output backtest-recompute-2023-2025.json --markdown-output backtest-recompute-2023-2025.md
```

**结果（48 格全部有数据、全部产生成交）：**

| 对比 | 可比格 | 收益变化格 | 成交笔数变化格 | 平均 \|Δ收益\| |
|---|---|---|---|---|
| `fe1aff5` → 2.1（全部修复） | 48 | 48 | 12 | 0.01936 |
| `0000db7` → 2.1（仅 A2/A3 段） | 48 | 48 | 4 | 0.014549 |

- 当前 2.1 基线：48 格中 **22 格正收益**，平均 `total_return = -0.014802`（样本内机械重算，不代表未来）。
- 结论不变：**这是「口径修复前后」的机械差异**，不是盈利承诺；不得外推为「策略盈利/必亏」。
- 工作区产物：`.quant-desk/artifacts/backtest-recompute-2023-2025-20261225.json`、`backtest-recompute-2023-2025-20261225.md`
- 数据源：容器内 `daily_quote` 只读导出 → `/tmp/qts_bars_2025.json`（4 标的 × 727/725 根）→ 本地 `--bars-json` 跑（本地 venv 无 psycopg2，故 `--from-db` 在容器内跑；容器内无 git，故 legacy 对比在本地跑）。

**同日脚本修正**（`fix/recompute-2025-window`）：`_LIMITATIONS` 第 1 条由「2025 年仅有 5 个代码有行，窗口选 2023–2024」改为「2026-12-21 已回补 2025 数据（1,105,681 行 / 4,613 只），窗口可选 2023–2025」；`DEFAULT_END_DATE` 由 `20241231` 改为 `20251231`。
