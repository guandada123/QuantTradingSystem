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
> - `freshness` 由文件 mtime 与固定阈值（7 天，覆盖最长连续休市）比较得出：`fresh` = 未超阈值、`stale` = 已超阈值（读取有效但数据可能陈旧）、`unknown` = stat 失败或未读取。**stale 只降 freshness 标记，不改变 status 判定**——主路径读到陈旧但 schema 有效的文件，`status` 仍是 `healthy`/`empty`，须结合 `freshness` 判断是否需人工介入。
> - `reason` 的故障原因现在区分：`missing`（文件不存在）/ `unreadable:<ErrType>`（stat/读失败）/ `too_large`（超过 512 KiB 上限，不读取）/ `decode_error`（非法 UTF-8 字节）/ `invalid_json`（JSON 解析失败）/ `invalid_schema`（结构校验不过）。
> - `age_seconds` 为 freshness 的原始秒数，未读取时 `null`。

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
- 若 `empty` 出现：确认是**真实空仓**（`reason == "primary_valid"`）而非故障（`reason == "missing"`）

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
| 7 | 记一行 | 在下方「首周按路统计」表追加当日行 | 日期 / 双路 source / freshness / total_stocks / 判定 |

**判定规则**：

- 双路 `source == "primary"` → 该日主路径命中 ✅
- 任一 `source == "fallback"` → 记录为回退（按口径计，不视为故障）
- 任一 `status == "unavailable"` → ⚠️ 排查数据源（`/tmp/claw_data` 挂载、文件内容、fallback 目录）；**不得回滚**，见「触发回滚条件」
- 产物缺失 / launcher 无当日日志 → 先查 launchd（`launchctl list`、`launchctl print`），确为漏跑则手动 `launchctl kickstart gui/$(id -u)/com.user.wb-realtime-signal` 补跑并如实记录为补跑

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
