# P0-3 修复生效观测（首周按路统计）

> 2026-12-13 由合并提交 `0bb1776` 引入。本文档说明如何观测 P0-3 修复在真实运行中的生效情况，无需额外代码。

## 背景

P0-3 事故：主路径 `/tmp/claw_data` 未挂载 → 静默走 fallback → fallback 路径也错 →
「Claw portfolio.json not found, using empty」→ 股票列表 0 只 → 报告为空。

修复（`strategy-service/scripts/live_pipeline.py`）：

1. `_valid_portfolio` / `_valid_watchlist` 结构校验：区分**合法空** / **schema 不可用**
2. `_read_claw_source`：主备逐路诊断，六字段状态（`status / source / empty / errors / reason / freshness`），不抛异常
3. `read_claw_snapshot`：单周期快照，`claw_sources` 透传进报告

## 观测方法（无需代码改动）

每日报告输出 `live_signals.json` 中新增 `claw_sources` 字段，其形态：

```json
{
  "portfolio": {
    "status": "healthy | empty | fallback | unavailable",
    "source": "primary | fallback | null",
    "reason": "primary_valid | invalid_schema | missing | decode_error | too_large | ...",
    "errors": {"primary": "missing", "fallback": "invalid_schema"},
    "freshness": "fresh | stale | unknown",
    "age_seconds": 12345
  },
  "watchlist": { "...同构..." }
}
```

> **字段语义（2026-12-13 修订）**：
> - `freshness` 比较实际读入文件描述符的 mtime 与 7 天阈值：`fresh` = 非负年龄且不超阈值、`stale` = 超过阈值、`unknown` = 无 mtime、mtime 在未来或未读取。**只改变 freshness，不改变 status**。
> - 故障原因区分 `missing`（文件不存在）、`unreadable:<ErrType>`（打开/读失败）、`too_large`（最多读取 512 KiB + 1 字节，超限即拒绝解析）、`decode_error`、`invalid_json`、`invalid_schema`。
> - `age_seconds` 为非负年龄取整后的秒数，年龄未知为 `null`；阈值比较在取整之前进行。

**首周按路统计口径**（每个交易日记一行，取当日 09:42 首次运行；13:10 次运行仅在与首次不一致时补记；手动 `--stocks` 运行的 watchlist 为 `not_read`，不计入）：

| 指标 | 计算方式 |
|---|---|
| 主路径命中率 | 计 `source == "primary"` 的天数 / 7 |
| 回退率 | 计 `source == "fallback"` 的天数 / 7 |
| 不可用率 | 计 `status == "unavailable"` 的天数 / 7 |
| 空态率（合法空） | 计 `status == "empty"` 的天数 / 7 |

**通过判据**：

- 主路径命中率 ≥ 6/7（正常环境应持续 primary，fallback 仅在主路径故障时出现）
- `unavailable` 出现 0 次（修复后不再出现「not found, using empty」静默空）
- `empty` 表示所选来源通过 schema 校验且内容为空。主路合法空为 `source=primary, reason=primary_valid`；备用合法空为 `source=fallback, reason=<主路故障>`（例如 `missing`），同时计入回退与合法空。两路均失败是 `status=unavailable, source=null`，不是合法空。

### 首周按路统计（2026-12-14 至 12-22）

每格依次为 `source / status / reason / freshness`。分路保留 09:42 自动首跑的原始记录；另核验 13:10，异常或缺报记入同一行，不另加样本。上午缺报不得以午后正常或人工补跑替代。唤醒时合并触发不拆成两个时点；合并、时间归属不明、人工补跑和 `not_read` 均不充当正常样本。

| 日期 | 09:42 portfolio | 09:42 watchlist | total_stocks | 13:10 对照 / 异常与补跑 | 日判定 |
|---|---|---|---:|---|---|
| 12-14 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 1 | 一致；陈旧标记见下文 | 双路主路命中 |
| 12-15 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 1 | 一致（13:10:06 启动、13:10:09 退出码 0；双端 952 B 逐字节一致；diff 仅 2×age_seconds 与 generated_at） | 上午双路主路命中；09:42:07 启动、09:42:09 退出码 0；双端 953 B 逐字节一致 |
| 12-16 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 1 | 一致（13:10:04 启动、13:10:06 退出码 0；双端 953 B 逐字节一致；diff 仅 2×age_seconds 与 generated_at） | 上午双路主路命中；09:42:07 启动、09:42:09 退出码 0；双端 953 B 逐字节一致 |
| 12-17 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 1 | 一致（13:10:02 启动、13:10:03 退出码 0；双端 1003 B 逐字节一致；diff 仅 2×age_seconds 与 generated_at；摘要新增 valid_signals=1 / no_data_signals=0，来源字段不变） | 上午双路主路命中；09:42:03 启动、09:42:05 退出码 0；双端 1003 B 逐字节一致 |
| 12-18 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 1 | 一致（13:10:03 启动、13:10:05 退出码 0；双端 1375 B 逐字节一致；diff 仅 2×age_seconds 与 generated_at；摘要 buy_signals=1，来源 watchlist） | 上午双路主路命中；09:42:02 启动、09:42:04 退出码 0；双端 1372 B 逐字节一致；首次出现买入信号 002338.SZ 奥普光电（source=watchlist，combo=BUY，realtime={} 空） |
| 12-21 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 1 | 不一致（13:10:04 启动、13:10:06 退出码 0；双端 9982 B 逐字节一致；13:10 total_stocks=16，因 11:12 盘中部署 `321103b` 修复 optimized_pool 补充，非数据源异常；diff 378 行） | 上午双路主路命中；09:42:02 启动、09:42:04 退出码 0；双端 1774 B 逐字节一致；摘要新增 realtime 可执行性字段（executable 0 / unexecutable 1）；容器 `PAPER_TRADE_ENABLED=true` 模拟盘执行 enabled（planned 0 / filled 0） |
| 12-22 | primary / empty / primary_valid / fresh | primary / healthy / primary_valid / stale | 16 | 不一致（来源字段一致；13:10:04 启动、13:10:07 退出码 0；双端 9981 B 逐字节一致；信号明细变动：4 只 SELL↔HOLD 互换（000333→HOLD、600519→HOLD、002049→SELL、600522→SELL），计数不变（buy 0 / sell 6 / hold 10）；unified diff 360 行（实质 318 行：实时价格/盘口、as_of、signal_status、executable、invalid_reasons 等随价重算；仅 age/generated_at 属时间字段）） | 上午双路主路命中；09:42:03 启动、09:42:05 退出码 0；双端 9974 B 逐字节一致；total_stocks=16、buy 0 / sell 6 / hold 10、executable 15 / unexecutable 1、realtime_coverage 1.0 |

### 首周汇总（2026-12-14 至 12-22，7 个交易日，12-22 18:3x 完成）

**样本**：7 个交易日（12-14、15、16、17、18、21、22）的 09:42 自动首跑各 1 条，共 7 条；缺报 0 天，人工补跑 0 条。13:10 对照 7 次均正常运行（退出码 0、双端逐字节一致）；其中 12-21 13:10 因盘中部署 `321103b` 出现股票池 1→16 的扩容，12-22 13:10 因实时价格重算出现 4 只 SELL↔HOLD 互换（计数不变）——两日两路 `claw_sources` 字段不变，按口径在同行 13:10 栏记「不一致」而非新增样本。

| 路径（09:42） | 主路命中 | 回退 | 不可用 | 合法空 | 可评数 N | 缺报/不可评 |
|---|---|---|---|---|---|---|
| portfolio | 7/7 | 0/7 | 0/7 | 7/7（全 primary_valid） | 7 | 无 |
| watchlist | 7/7 | 0/7 | 0/7 | 0/7（healthy 7/7） | 7 | 无 |

- portfolio 7 天：`source=primary` 7/7、`status=empty` 7/7、`reason=primary_valid` 7/7、`freshness=fresh` 7/7（`age_seconds` 93–1901）。
- watchlist 7 天：`source=primary` 7/7、`status=healthy` 7/7、`reason=primary_valid` 7/7、`freshness=stale` 7/7（`age_seconds` 10,258,142–10,949,339 秒）。
- 13:10 对照：两路同样 7/7 `primary` / `primary_valid`，无回退、无 `unavailable`。

**补充口径说明**：13:10 栏的「不一致」仅表示该次对照与 09:42 首跑存在差异（12-21 为票池扩容、12-22 为价格重算），均不改变首周判据所依据的 09:42 首跑样本，也不构成回滚触发条件。

**判据核对**：

- 主路径命中率 ≥ 6/7：portfolio 7/7 ✅、watchlist 7/7 ✅
- `unavailable` 出现 0 次：0 ✅
- `empty` 须为 `primary_valid`：portfolio 7/7 为 `source=primary, reason=primary_valid` ✅
- 结论：三项判据均满足，**P0-3 修复在首周真实运行中生效**；未触发回滚条件（无 `unavailable`、无 `claw_sources` 缺失、无合法数据被误判 `invalid_schema`）。

**同期观察（不改变上述判据）**：

1. 观察列表数据文件 `Claw/.workbuddy/data/simulation/watchlist.json` 文件 mtime 为 2026-08-17 16:13，7 天全部 `stale`（约 120–127 天）。12-18 首次出现的买入信号 002338.SZ（`source=watchlist`）与当日 `unexecutable_signals=1` 均来自该陈旧来源；该文件未更新属业务数据侧事项，不是 `claw_sources` 链路问题。
2. 报告结构在周内随同仓库其他提交变化：12-17 起 `summary` 增 `valid_signals` / `no_data_signals`（`7f217b8`）；12-21 起增 `realtime_*` / `executable_signals` / `unexecutable_signals` 及 `warnings`（`3159dcd`）；12-21 11:12 `321103b` 修复 `optimized_pool` 补池后 `total_stocks` 1→16，12-22 维持 16（buy 0 / sell 6 / hold 10）。
3. 12-20 23:15 起容器 `PAPER_TRADE_ENABLED=true` 使 SIM_001 模拟盘在无参运行后自动执行（`764dbc8`）：12-21、12-22 生成 `paper_trades_*.json`，`planned=0`、`filled=0`、`skipped` 均为 6（SELL 但 `no_position`），未产生任何成交，本观测的退出码与报告契约未受影响。
4. 12-22 下午与上午信号明细有 4 只 SELL↔HOLD 互换（000333、600519→HOLD；002049、600522→SELL），汇总计数不变（buy 0 / sell 6 / hold 10），属实时价格驱动的正常重算。

## 触发回滚条件

- 连续 2 天 `status == "unavailable"` → 先排查数据源（`/tmp/claw_data` 挂载、文件内容、fallback 目录）。`unavailable` 表示数据源故障被如实暴露，**不是**修复失效，不得因此回滚（回滚会让「静默空报告」重新隐身）
- 仅当出现修复本身的缺陷（`claw_sources` 字段缺失、pipeline 因本修复崩溃、合法数据被误判 `invalid_schema`）→ 回滚 `0bb1776`
- 报告再次出现「Claw portfolio.json not found, using empty」字样 → 立即排查

---

## 实测验证记录

### 2026-12-13 17:35 容器内实跑（手动，只读）

命令：`docker exec quant-strategy python3 /app/scripts/live_pipeline.py --output /tmp/p03_verify_<ts>.json`
（未加 `--push`，未触碰执行链，输出到 `/tmp` 临时文件）

| 字段 | 实测值 | 判定 |
|---|---|---|
| `portfolio.status` | `empty` | 合法空 |
| `portfolio.source` | `primary` | 主路径命中 ✅ |
| `portfolio.reason` | `primary_valid` | schema 有效，非故障 ✅ |
| `watchlist.status` | `healthy` | ✅ |
| `watchlist.source` | `primary` | 主路径命中 ✅ |
| `summary.total_stocks` | `1`（002338.SZ） | 不再 0 只 ✅ |

**结论**：P0-3 修复在真实容器环境生效——`claw_sources` 六字段完整产出，静态空（`unavailable`）与真实空仓（`empty` + `primary_valid`）已能区分，股票列表正常读到 1 只来自 Claw 持仓。

### 2026-12-14 09:42 首个调度触发（launchd 端到端，自动）

首个交易日自动触发验证（launchd → launcher → realtime_pipeline.sh → 容器内 live_pipeline）：

| 环节 | 实测 | 判定 |
|---|---|---|
| launcher 日志 | `09:42:06 交易日，开始实时信号管线` → `09:42:08 管线退出码=0` | 交易日分支 rc=0 正确 ✅ |
| launchd 状态 | `last exit code=0`、`runs=2`、`state=not running`（执行完退出） | ✅ |
| 产物·容器 | `/app/output/live_signals_20261214_0942.json`（953B）+ 容器内 `live_signals_latest.json` 软链正确指向 | ✅ |
| 产物·Claw | `output/live_signals_20261214_0942.json`（953B） | 双处落盘 ✅ |
| `portfolio` | `empty` / `primary` / `primary_valid` / `fresh`（age 1708s≈28min） | 主路命中 + 合法空 ✅ |
| `watchlist` | `healthy` / `primary` / `primary_valid` / **`stale`（age 10258142s≈118.7 天）** | 主路命中 + 陈旧被标记 ⚠️ |
| `summary.total_stocks` | `1`（002338.SZ 奥普光电），0 买 / 0 卖 / 1 持有 | 非空报告 ✅ |

**结论**：首个调度触发端到端成功。`claw_sources` 双路均为 `primary` 命中，非空报告（1 只）。**M3 `freshness` 功能在真实运行中首次生效**——`watchlist.json` 自 2026-08-17（mtime）未更新，被正确标 `stale`，同时 `status` 仍为 `healthy`（schema 有效），符合「stale 只降 freshness 标记、不改 status」的设计。

**附：`live_signals_latest.json` 软链范围**——该软链**只在容器内 `/app/output/` 维护**（`realtime_pipeline.sh:66` `LATEST_LINK`），Claw 本地 `output/` 侧只有带时间戳的文件、无 latest 软链，属既有设计而非故障。

### 2026-12-14 13:10 第二次调度触发（与首次一致，按口径不补记）

| 环节 | 实测 | 判定 |
|---|---|---|
| launcher 日志 | `13:10:04 交易日，开始实时信号管线` → `13:10:05 管线退出码=0` | ✅ |
| launchd 状态 | `last exit code=0`、`runs=3`、`state=not running` | ✅ |
| 产物·容器 | `/app/output/live_signals_20261214_1310.json`（952B） | ✅ |
| 产物·Claw | `output/live_signals_20261214_1310.json`（952B） | 双处落盘 ✅ |
| `portfolio` | `empty` / `primary` / `primary_valid` / `fresh`（age 619s） | 与 09:42 一致 ✅ |
| `watchlist` | `healthy` / `primary` / `primary_valid` / `stale`（age 10270619s） | 与 09:42 一致 ✅ |
| `summary.total_stocks` | `1`（0 买 / 0 卖 / 1 持有），portfolio_value 51133.99 | 一致 ✅ |

**判定**：与 09:42 首次运行逐字段一致（JSON diff 仅 `age_seconds` ×2 与 `generated_at`，共 3 行）→ **按口径不补记统计行**（13:10 仅在与首次不一致时补记）。

**下一观测点**：2026-12-15（周二）09:42（12-14 19:0x 核验：`is_trading_day.py 2026-12-15` → 交易日 rc=0；plist Weekday 1–5 × 09:42/13:10 已载入）。

### 📋 每日核验清单（12-15 起每日复用）

**核验时机**：交易日 09:42 触发后（建议 09:45 后）；13:10 次运行仅在与首次不一致时补记。清单由 12-14 09:42 首轮核验流程固化而成。

| 步骤 | 核验内容 | 命令 / 位置 | 预期 |
|---|---|---|---|
| 1 | launcher 日志 | `tail -n 20 ~/.agent-autoloop/logs/wb-realtime-signal.log` | 当日出现「09:42:xx 交易日，开始实时信号管线（无参分支，不推群）」→「管线退出码=0」 |
| 2 | launchd 状态 | `launchctl list \| grep wb-realtime-signal` | `- 0 com.user.wb-realtime-signal`（last exit 0，state 非 running） |
| 3 | 产物·容器 | `docker exec quant-strategy ls -l /app/output/` | 当日 `live_signals_YYYYMMDD_0942.json` 存在 |
| 4 | 产物·Claw | `ls -l /Volumes/ZHITAI/WorkBuddy/Claw/output/live_signals_YYYYMMDD_0942.json` | 存在（双处落盘） |
| 5 | `claw_sources.portfolio` | 读当日产物 JSON | `status: empty/healthy`、`source: primary`、`reason: primary_valid`、`freshness: fresh/stale` |
| 6 | `claw_sources.watchlist` | 同上 | `source: primary`；`freshness` 预期 `stale`（watchlist 自 2026-08-17 未更新，属设计内标记） |
| 7 | 回填当日行 | 在上方「首周按路统计」表填写对应日期，不新增行 | 上午双路分别记录；下午填一致或具体异常，附缺报、合并、补跑等备注 |

**判定规则**：

- portfolio 和 watchlist **分别**计 `source=primary` 命中、`source=fallback` 回退、`status=empty` 合法空；备用合法空同时计回退和空。`status=unavailable` 记该路不可用并排查数据源，见「触发回滚条件」。
- 缺日志或产物时先核对两个时点的日志、产物和系统睡眠/唤醒记录。不明原因标不可评；确需人工补跑须单列，不替代原时点。13:10 的异常写在当日行，不把全日记为正常。

## ✅ 实时调度链已接线（2026-12-13，用户裁定的「恢复实时调度（不推群）」）

上文取证结论为接线前快照，用户已裁定恢复调度（不推群），2026-12-13 完成接线：

| 链路环节 | 实际配置 |
|---|---|
| 调度入口 | `~/Library/LaunchAgents/com.user.wb-realtime-signal.plist`，StartCalendarInterval = 交易日(Weekday 1-5) **09:42 / 13:10** 两个时点，避开 09:25-09:40 / 15:40-16:55 |
| 启动器 | `~/.local/bin/wb-realtime-signal-launcher.py`——**授权 python**（`~/.workbuddy/binaries`）起 → 派生 `/bin/bash realtime_pipeline.sh`，继承 TCC 授权，杜绝 launchd 下读外置卷静默 EPERM（与 claw-script-runner 同款） |
| 交易日判据 | 先跑 `is_trading_day.py`：rc=0 交易日 / rc=1 非交易日跳过 / rc=2 日历异常 fail-closed 不误跑 |
| 业务执行 | `realtime_pipeline.sh` **无参分支**（非 `--auto`）→ 容器内 `live_pipeline.py --output` 全量读取 portfolio+watchlist |
| 推送 | 不推飞书（无 `--push`） |

**为什么用无参分支而不用 `--auto`**（2026-12-13 实测确认）：`--auto` 会把自动取票转成 `live_pipeline --stocks`，而 `read_watchlist=not args.stocks` 会让 watchlist 侧变 `not_read`——观测口径丢失半边。无参分支走容器内 `build_stock_list` 全量读取（portfolio+watchlist），`claw_sources` 双路均可见。

**验证**（2026-12-13 17:48）：`launchctl kickstart` 实触发 → 周日 `is_trading_day` rc=1 正确跳过，日志无 EPERM、无异常。首个调度触发 = **2026-12-14（周一）09:42**（12-13 周日为非交易日，周日与周一之间无交易日）。

**首周按路统计窗口**：自 2026-12-14（周一）起，连续 7 个交易日各记一行（12-14/15/16/17/18 为一周工作日，12-21/22 为下一周工作日），12-22（周二）收官汇总（12-19 是周六，非交易日，不可作为收官日）。

**观测产物落点**：容器 `/app/output/live_signals_YYYYMMDD_HHMM.json`（容器内最新软链 `live_signals_latest.json` 指向当日产物）+ `docker cp` 拉回 Claw `output/live_signals_YYYYMMDD_HHMM.json`。**注意：latest 软链只在容器内维护，Claw 本地 `output/` 无 latest 软链，只有带时间戳文件**（既有设计）。

**安全核查（2026-12-13 18:2x 上线前取证，确认盘中调度无真实交易风险）**：

| 检查项 | 结论 |
|---|---|
| `live_pipeline.py` 是否调用下单/执行 API | 无——全脚本仅 SELECT 行情、生成报告、写输出，零 `execution`/`submit_order`/交易调用 |
| `AUTO_EXECUTE_SIGNALS` 定义与用途 | `core/config.py:61` 默认 False；**compose 显式注入 `=true`（`docker-compose.yml:45` 字面量，容器 env 实测 `true`）**；`api/execution.py:37` 仅在 POST `/signal-execute` 时检查——而**该 API 无任何内部调用方**（全仓 grep 仅定义处 + 测试；Claw 仓与 `~/.agent-autoloop` 亦无），不存在进程主动触发下单。**但存在运行时改开关的入口**：`GET /config`（读当前值）+ `POST /config`（改 `settings.AUTO_EXECUTE_SIGNALS`，仅内存、不持久化）——若未来外部进程 POST `/config {enabled: true}` 后调 `/signal-execute`，会放行 |
| 交易执行的性质 | 即使 `/signal-execute` 被调用，`execution-service/services/order_manager.py:190` `execute_order` 的 docstring 明确为**「模拟执行订单（orchestrator）」**——写 DB `orders`/`trades` 表并推送飞书/WS，**不接任何券商接口**。全链路为模拟账本路径，无实盘下单通道 |
| 端口暴露面 | `quant-strategy` 只绑 `127.0.0.1:8000`、`quant-execution` 只绑 `127.0.0.1:8001`（compose:22/94），均未暴露局域网，外部无法直接 POST 上述端点 |
| 容器后台定时任务 | `main.py` 注册的调度任务全为报告/数据类：`daily_data_refresh`/`daily_close_settle`（写 `daily_snapshots` 快照，不触碰订单表）/`ai_review`/`market_scan`（只读查询）/`market_snapshot`/`health_check`——无信号轮询、无执行链 |
| 结论 | 盘中 09:42/13:10 调度跑 `realtime_pipeline.sh` 只产生信号报告 JSON，全链路无真实下单路径；`AUTO_EXECUTE_SIGNALS=true` 是既有历史配置，且即便被调用也只是模拟账本、无实盘通道。**观测窗口可正常开启** |

> 例外说明：若未来有外部进程（如中台、人工触发）POST `/signal-execute`，`AUTO_EXECUTE_SIGNALS=true` 会放行。当前无此调用方，属「配置潜在风险、无实际路径」。

## 收官后状态与后续（2026-12-22 22:5x 记录）

**首周观测已于 2026-12-22 收官（7/7，判据全过，结论见「首周汇总」节）。**

**调度现状**：`com.user.wb-realtime-signal` 仍载入且 12-23（交易日）起照常 09:42 / 13:10 运行（`launchctl list` → `- 0`，plist StartCalendarInterval Weekday 1–5 × 09:42/13:10 未变）。首周结束后它继续每个交易日产出 `live_signals_YYYYMMDD_HHMM.json` 与 `claw_sources`——这是正常持续运行，不是观测任务的一部分。

**若后续要回到「观测期外」的常态**：
- 本手册的七日统计口径与判据仅适用 12-14 至 12-22 窗口；12-23 起的报告不再计入首周统计。
- 调度是否继续由用户裁定（12-13 裁定为「恢复实时调度（不推群）」）；若要停：`launchctl bootout gui/$(id -u)/com.user.wb-realtime-signal` + `launchctl disable`（两动作，防重启复活），并视需要同步停用 plist。
- 继续运行时的看护沿用「触发回滚条件」三条；`claw_sources` 字段、双端落盘与逐字节一致仍适用。

**仍未闭合（与本手册无关）**：审计问题档 H1–H4 / M1–M6 / L1–L6 原条文缺（未知不代签）；watchlist.json 自 2026-08-17 未更新（`stale` 设计内标记）；12-21 起模拟盘自动执行启用但 0 成交。
