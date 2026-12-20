# 模拟盘纸面成交（2026-12-20 用户授权）

## 是什么

`live_pipeline` 在交易日 09:42 / 13:10 生成信号报告并写 `signal_log` / `evidence_log` 之后，
若 `PAPER_TRADE_ENABLED` 为真，则对报告中 `executable == True` 的 BUY/SELL 信号，向 execution-service
提交 **SIM_001** 的限价单，走数据库模拟成交（更新 `orders` / `trades` / `positions` / `accounts`）。
**不调用 MiniQMT，不写 Claw 实盘账本 `.workbuddy/data/user/portfolio.json`，`AUTO_EXECUTE_SIGNALS` 保持 false。**

## 决策链

| 环节 | 规则 |
|---|---|
| 信号门槛 | `report.buy` / `report.sell` 中 `executable is True`（A4：实时行情 + 源时间戳 + 来源不陈旧）且价格 > 0 |
| BUY 数量 | `atr_kelly_position_size(price, atr14, equity=SIM_001.total_assets, regime_mult=情绪乘数)` → 现金约束（含佣金 万3 / 最低 5 元）→ 整手 100 股向下取整 → 不足 1 手不下单 |
| 情绪乘数 | `classify_sentiment(...)`，输入由 `daily_quote` 最近两个交易日收盘价近似（宽度 / 涨跌停 / 炸板）；缺失或非法 → fail-closed `regime_mult=0` → 当日不开新仓 |
| 策略生命周期 | `evaluate_strategy_lifecycle(signal_outcomes 聚合)`；`retire` → 禁止 BUY；样本为空 → `probation`（不阻止开仓） |
| SELL | 持仓 `available_quantity` 整手全卖；`opened_at` 日期 >= `trade_date`（当日买入，T+1）跳过 |
| 幂等 | 同一交易日 + 同一标的 + 同一方向已有 SIM_001 订单 → 跳过（09:42 与 13:10 两次运行不会重复买） |
| 持仓槽位 | 最多 3 只（对齐 `RiskConfig.max_total_positions`） |
| 交易时段 | execution-service `order_validator.check_trading_hours` 兜底（非交易时段 / 周末拒绝） |

## 边界与不变量

- 账户常量 `PAPER_ACCOUNT_ID = "SIM_001"` 写死在 `strategy-service/services/paper_trader.py`，
  没有任何参数 / 环境变量可指定其它账户；`REAL_001` 一律拒绝。
- 不导入 MiniQMT / 券商客户端；实盘账本只读约束不变（见 `docs/account-source-map.md`）。
- `AUTO_EXECUTE_SIGNALS` 仍为 false（实盘自动执行保持关闭）。
- 3-2 执行闸门保持现状：默认 `shadow_only`、`trading_allowed` 恒 False；本次未把 paper_trader 挂在闸门上
  （闸门的 `positive_expectancy` 需要 ≥30 条 `signal_outcomes`，样本未积累前会全部 blocked）。
- 飞书成交 / 拒绝告警：SIM_001 的标题带【模拟盘】并显示「**账户**：模拟盘（SIM_001）」行，避免与实盘混淆。

## 开关

- 代码默认关闭：仅 `PAPER_TRADE_ENABLED ∈ {1,true,yes,on}` 时执行。
- `docker-compose.yml` strategy-service environment：`PAPER_TRADE_ENABLED=${PAPER_TRADE_ENABLED:-true}`
  （2026-12-20 用户授权后在 compose 显式打开）。
- 关闭方法：`.env` 设 `PAPER_TRADE_ENABLED=false` 后 `docker compose up -d --no-deps strategy-service`。

## 输出与核对

- 每次执行写 `/app/output/paper_trades_<YYYYMMDD_HHMMSS>.json`（计划 / 跳过原因 / 情绪阶段 / 生命周期 / 每单结果），
  日志行：`模拟盘成交: status=... planned=... filled=... rejected=... skipped=... file=...`。
- 只读核对 SQL（`BEGIN TRANSACTION READ ONLY` 内执行）：

```sql
SELECT order_id, ts_code, direction, price, quantity, status, order_source, created_at
FROM orders WHERE account_id = 'SIM_001' ORDER BY created_at DESC LIMIT 20;

SELECT trade_id, ts_code, direction, price, quantity, trade_date
FROM trades WHERE account_id = 'SIM_001' ORDER BY created_at DESC LIMIT 20;

SELECT ts_code, total_quantity, available_quantity, cost_price, opened_at
FROM positions WHERE account_id = 'SIM_001';

SELECT account_id, total_assets, available_cash, market_value
FROM accounts WHERE account_id = 'SIM_001';
```

## 已知近似与限制

- 市场宽度 / 涨跌停家数由 `daily_quote` 最近两个交易日收盘价近似：涨停 / 跌停 / 炸板阈值按代码前缀
  （300/301/688/689 → 19.5%，4/8/920 → 29.5%，其它 9.75%），ST 5% 未单列；不是交易所精确统计。
- `signal_outcomes` 为空时 Kelly 的 win_rate / payoff_ratio 不传（Kelly 权重 0，按单笔风险预算 1% 与
  单票上限 30% 取更紧者定量）；生命周期为 `probation`。
- 情绪阶段→仓位上限映射是「初始未验证假设」（见 `services/market_sentiment.py` docstring），
  本次只用于模拟盘定量，不接实盘。
- 模拟盘沿用 execution-service 既有费用口径：佣金万 3（最低 5 元）、卖出印花税千 1。
- 上述信号 / 情绪 / 生命周期模块的**只读性质不变**：它们仍返回 `read_only` / `shadow` 字段；
  接线只在 `paper_trader` 这一层，实盘决策路径不读取它们。
