# 模拟盘纸面成交（2026-12-20 授权；2026-12-21「模拟盘给最高授权操作不做限制」）

## 是什么

`live_pipeline` 在交易日 09:42 / 13:10 生成信号报告并写 `signal_log` / `evidence_log` 之后，
若 `PAPER_TRADE_ENABLED` 为真，则对报告中的 BUY/SELL 信号，向 execution-service 提交 **SIM_001** 的限价单，
走数据库模拟成交（更新 `orders` / `trades` / `positions` / `accounts`）。
**不调用 MiniQMT，不写 Claw 实盘账本 `.workbuddy/data/user/portfolio.json`，`AUTO_EXECUTE_SIGNALS` 保持 false。**

## 决策链（2026-12-21 起：不做限制）

| 环节 | 规则 |
|---|---|
| 信号门槛 | `report.buy` / `report.sell` 中带正价格即可（不再要求 `executable == True`） |
| BUY 数量 | **把当前可用现金在本次 BUY 候选间等分**，每只按等分预算向下取 100 股整数手（含佣金 万3 / 最低 5 元）；不足 1 手跳过 |
| 不做限制 | 不看情绪 `regime_mult`、不看策略生命周期、不限单票仓位（不再 30%）、不限持仓只数（不再 3 只）、允许对已有持仓加仓 |
| SELL | 持仓 `available_quantity` 整手全卖；`opened_at` 日期 >= `trade_date`（当日买入，T+1）跳过 |
| 幂等 | 同一交易日 + 同一标的 + 同一方向已有 SIM_001 订单 → 跳过（09:42 与 13:10 两次运行不会重复买） |
| 交易时段 | execution-service 对 SIM_001 **免检**（可在非交易时段下单）；REAL_001 仍受 `ALLOW_OFF_HOURS_TRADING=false` 限制 |
| 风控前置 | execution-service `/api/v1/orders/create`、`/submit` 对 SIM_001 **跳过** `pre_trade_check`（资金充足性仍由 `PositionManager.open_position` 兜底，不会透支） |

情绪周期 / 策略生命周期 / 市场宽度仍在结果 JSON 中计算并记录（`sentiment`、`lifecycle`），**仅作参考，不参与限制**。

## 边界与不变量

- 账户常量 `PAPER_ACCOUNT_ID = "SIM_001"` 写死在 `strategy-service/services/paper_trader.py`，
  没有任何参数 / 环境变量可指定其它账户；`REAL_001` 一律拒绝。
- 不导入 MiniQMT / 券商客户端；实盘账本只读约束不变（见 `docs/account-source-map.md`）。
- `AUTO_EXECUTE_SIGNALS` 仍为 false（实盘自动执行保持关闭）。
- 3-2 执行闸门保持现状：默认 `shadow_only`、`trading_allowed` 恒 False；本次未把 paper_trader 挂在闸门上。
- 飞书成交 / 拒绝告警：SIM_001 的标题带【模拟盘】并显示「**账户**：模拟盘（SIM_001）」行，避免与实盘混淆。
- 保留的机械约束：100 股整手（execution-service 输入校验强制）、T+1（`opened_at` 判断）、
  同交易日+标的+方向一单（幂等）、价格必须 > 0（无价无法成交）。

## 开关

- 代码默认关闭：仅 `PAPER_TRADE_ENABLED ∈ {1,true,yes,on}` 时执行。
- `docker-compose.yml` strategy-service environment：`PAPER_TRADE_ENABLED=${PAPER_TRADE_ENABLED:-true}`
  （2026-12-20 用户授权后在 compose 显式打开）。
- 关闭方法：`.env` 设 `PAPER_TRADE_ENABLED=false` 后 `docker compose up -d --no-deps strategy-service`。

## 输出与核对

- 每次执行写 `/app/output/paper_trades_<YYYYMMDD_HHMMSS>.json`（计划 / 跳过原因 / 情绪阶段 / 生命周期 /
  每单结果；顶层 `"unrestricted": true`），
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

- 市场宽度 / 涨跌停家数由 `daily_quote` 最近两个交易日收盘价近似（仅记录，不参与限制）：
  阈值按代码前缀（300/301/688/689 → 19.5%，4/8/920 → 29.5%，其它 9.75%），ST 5% 未单列。
- 模拟盘沿用 execution-service 既有费用口径：佣金万 3（最低 5 元）、卖出印花税千 1。
- 情绪 / 生命周期模块本身保持只读性质（`read_only` / `shadow` 字段），实盘决策路径不读取它们。
- 「不做限制」只作用于 **SIM_001**；REAL_001 的交易时段、风控前置、自动执行开关全部维持原状。
