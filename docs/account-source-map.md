# 账户与持仓数据来源映射

> 核对日期：2026-12-19（只读核对，代码基线 `main`）。本文档固定账户标识、持仓来源、报告口径与影子边界，不改变任何交易行为或调度配置。
> **冻结状态（2026-12-20）：** 经全权委托确认，本文件的映射、报告口径与边界作为当前正式口径。

## 1. 映射总表

| account_id | 类型 | 权威来源 | 写入链路 | 读取/镜像位置 | 说明 |
|---|---|---|---|---|---|
| `REAL_001` | `REAL` 实盘账户 | Claw 实盘账本 `~/WorkBuddy/Claw/.workbuddy/data/user/portfolio.json`（国金证券，人工按券商 APP 截图确认结构 + 行情刷新；schema：`holdings` 列表 + `summary`） | `scripts/sync_live_portfolio.py`，本机 cron 工作日 17:10 只读真源后写库 | `accounts`（id=2）、`positions`（account_id=`REAL_001`）、`daily_snapshots.data.accounts.REAL_001` | **只读镜像，不是交易账本**；券商成交事实以券商为准；Claw 文件本身不含 `account_id`，映射定义在同步脚本中 |
| `SIM_001` | `SIMULATION` 模拟账户 | Claw 模拟盘 `~/WorkBuddy/Claw/.workbuddy/data/simulation/portfolio.json`（schema：`positions` 字典 + `cash` + `config`；仓库副本 `shared/claw_data/portfolio.json` 与源文件逐字节一致） | 同一 `scripts/sync_live_portfolio.py` 更新 `accounts`（id=1）与 `daily_snapshots.data.accounts.SIM_001` | 策略容器将 Claw 模拟盘目录只读挂载到 `/tmp/claw_data`（compose 变量 `CLAW_SIM_DIR`）；`strategy-service/scripts/live_pipeline.py` 只读该文件 | 当前为 0 持仓；**信号报告中的 `portfolio_value` 是这里 `cash` 的口径**，与 `REAL_001` 无关 |

## 2. 两份同名 `portfolio.json` 不可混用

- `live_pipeline.py` 的 `_read_claw_source("portfolio.json", _valid_portfolio, ...)` 读取的是 `/tmp/claw_data/portfolio.json`（模拟盘挂载），校验器要求 `positions` 为 dict。报告 `claw_sources.portfolio.status=empty/fresh` 且 `summary.portfolio_value=51133.99` 表示**模拟盘空仓**，与数据库 `SIM_001`（总资产 51133.99、0 持仓）一致。
- 数据库 `positions` 中的 3 条正持仓全部属于 `REAL_001`，来自 Claw 实盘 `holdings` 列表（3 条：600584 300 股、002185 500 股、588170 10000 份；`opened_at` 取自 `bought_date`）。实盘文件使用 `holdings` 列表结构，无法通过 `live_pipeline` 的模拟盘校验器，二者不是同一数据源。
- 不要把信号报告里的 `portfolio_value`（模拟盘现金）当成实盘账户资产，也不要用模拟盘 `portfolio` 的 `empty` 推断实盘空仓。

## 3. 同步时点、精度与已知限制

- **快照时差**：`REAL_001` 的 `accounts`/`positions` 是最近一个工作日 17:10 同步时的快照。如果 Claw 实盘文件在 17:10 之后被人工更新（例如晚间按最新券商 APP 截图确认持仓结构），数据库会保留旧快照直到下一个工作日 17:10，不会自动实时跟随。
- **数值精度**：`positions.cost_price`、`positions.current_price` 已扩展为 `numeric(10,3)`（迁移 `docs/migrations/2026-12-20_position_price_precision.sql`），可保留 Claw 的三位小数成本/价格（如 85.476、0.802）；`market_value`、`profit_loss`、`profit_loss_ratio` 直接写入 Claw 字段值。
- **来源性质**：实盘源为「券商 APP 截图人工确认结构 + 行情刷新」，不是券商 API 实时回报；其权威性依据用户确认与截图。
- **最大回撤**：`accounts.max_drawdown` 由 `sync_live_portfolio.py` 基于 `daily_snapshots` 中的账户 NAV 序列计算，只覆盖脚本上线后的快照，不代表完整历史最大回撤。
- **多账户过滤**：服务接口默认使用 `REAL_001`；`SIM_001` 仅作模拟盘展示与影子信号输入。

## 4. 隔离成交与更正记录（仅审计）

- 生产库存在 `trades_quarantine`（隔离成交）与 `trade_corrections`（交易更正）两张表，用于记录 2026-12 旧版 `GET /api/v1/risk/monitor` 读查询副作用造成的 `REAL_001` 本地镜像误平仓及后续镜像修复。
- 这些记录的 `order_id` 为空、无 `signal_id`/`order_id`/`trade_id` 串联，且更正说明明确「券商侧事实未独立核实，未回写券商数据」。它们**不是券商成交**，不得计入成交笔数、胜率或任何收益分母。
- `orders`/`trades` 主表为 0 行不代表「历史上从未出现任何记录」；准确表述为「委托与成交主表无记录，另有本地镜像事故的隔离与更正审计记录」。也不能据此推断 QTS 下过真实订单。
- 两张表的结构已归档在 `docs/migrations/2026-12-20_audit_tables.sql` 与 `docs/init.sql`（幂等 `IF NOT EXISTS`，不纳入 alembic 自动迁移，避免误删审计记录）；仍不进入 ORM 模型、API 或统计代码（`git grep` 在业务代码零引用），只作运维审计用途。**2026-12-20 决定：维持归档状态，不新增 alembic/ORM/API 代码。**

## 5. 信号账本与执行闸门影子边界

- `signal_log`（信号账本，19 列）不包含 `account_id` 或 `portfolio_snapshot_id`；`signal_outcomes`（信号结果）同样不含账户字段。3-1a/3-1b 是**账户无关的影子账本**。
- `services/execution_gate.py` 默认 `mode="shadow_only"`，允许模式为 `shadow_only`/`paper`，返回的 `trading_allowed` 恒为 `False`；3-2 只做影子/纸面评估。
- 在未完成显式设计变更（新增账户/快照标识字段、对账测试与数据源确认）前，不将信号账本或执行闸门绑定到 `REAL_001`，也不从信号报告反推账户状态。**2026-12-20 决定：维持账户无关影子账本与 `shadow_only` 闸门，不绑定实盘账户；** 如未来要绑定，需另开 PR 完成上述设计变更。
- **2026-12-20 用户授权「模拟盘成交」；2026-12-21「模拟盘给最高授权操作不做限制」**：新增 `strategy-service/services/paper_trader.py`——live_pipeline 在报告与账本之后，对 BUY/SELL 信号向 **SIM_001** 提交模拟盘限价单（经 execution-service `POST /api/v1/orders/submit` 数据库模拟成交，不调用 MiniQMT，不读写 Claw 实盘账本）。**不做限制**：不要求 `executable`、不看情绪/生命周期、不限单票仓位与持仓只数、允许加仓，可用现金在本次 BUY 候选间等分整手买入；execution-service 对 SIM_001 免交易时段检查与风控前置（REAL_001 的交易时段/风控前置/自动执行开关不变）。`PAPER_TRADE_ENABLED` 控制（代码默认 false，compose 默认 true）；账户常量固定 `SIM_001` 不可配置，`REAL_001` 一律拒绝；SIM_001 成交/拒绝告警标题带【模拟盘】。3-2 执行闸门仍只做影子评估（`trading_allowed` 恒 False），本次不改动其边界。详见 `docs/paper-trading.md`。

## 6. 只读核对命令

```bash
# 数据库（只读事务）
docker exec quant-postgres psql -X -U quant_user -d quant_trading -v ON_ERROR_STOP=1 -P pager=off \
  -c "BEGIN TRANSACTION READ ONLY;
      SELECT id, account_id, account_type, total_assets, available_cash, market_value, updated_at
      FROM accounts ORDER BY id;
      SELECT id, ts_code, total_quantity, available_quantity, cost_price, current_price,
             market_value, profit_loss, opened_at, account_id
      FROM positions ORDER BY id;
      SELECT count(*) AS quarantine_rows FROM trades_quarantine;
      SELECT count(*) AS corrections FROM trade_corrections;
      SELECT count(*) AS orders FROM orders;
      SELECT count(*) AS trades FROM trades;
      COMMIT;"

# 容器挂载与同步日志（只读）
docker inspect quant-strategy --format '{{range .Mounts}}{{.Source}} -> {{.Destination}} ({{.Mode}}){{"\n"}}{{end}}'
tail -20 /tmp/qts_sync_live.log
crontab -l | grep sync_live_portfolio
```
