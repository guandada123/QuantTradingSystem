# P0-3 修复生效观测（首周按路统计）

> 2026-12-12 由合并提交 `0bb1776` 引入。本文档说明如何观测 P0-3 修复在真实运行中的生效情况，无需额外代码。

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
    "reason": "primary_valid | invalid_schema | missing | ...",
    "errors": {"primary": "missing", "fallback": "invalid_schema"}
  },
  "watchlist": { "...同构..." }
}
```

**首周按路统计口径**（每日记一行，一周后汇总）：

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

- 连续 2 天 `status == "unavailable"` → 修复未生效，回滚 `0bb1776`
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

## ⚠️ 已知缺口：实时调度链未接线

取证结论（2026-12-13）：**`live_pipeline` 目前没有任何生效的定时调度**。

| 潜在调度位 | 实际状态 |
|---|---|
| `~/Library/LaunchAgents/*.plist` | 无 `realtime_pipeline` / `live_pipeline` / `sim_signal_advisor` 条目 |
| `crontab -l` | 只有 17:00 风控日报、17:10 组合同步、17:20 告警生成，**无 live 信号** |
| `.autopilot/rules.json`（中台 93 条规则） | 无匹配条目 |
| 容器 `/app/output/` 最新 live 报告 | `live_signals_20260623.json`（6 月） |
| Claw `output/live_signals_*.json` | `live_signals_advisor_latest.json` 停在 **10-19** |
| `realtime_pipeline.sh` 本身 | 存在（mtime 10-17），但无调用方 |

**影响**：本手册「每日记一行、一周后汇总」的前提（每日报告产出）不成立——首周按路统计**实际未开始**。上述 12-13 实跑是唯一一行数据，且来自手动触发。

**恢复路径（需产品决策，不擅自动手）**：`Claw/.workbuddy/scripts/realtime_pipeline.sh` 已具备完整能力（`--auto` 自动从 Claw 持仓+观察列表取票、可选 `--push` 推飞书）。接线方式二选一：
1. 加 launchd 条目，交易日定时（如 09:40 / 13:10）跑 `realtime_pipeline.sh --auto`，不推群；
2. 挂到中台 autoloop 规则，由巡检轮次顺带跑。

**为何不直接接线**：该脚本默认落在盘中运行策略计算，且 `--push` 会推飞书、compose 里 `AUTO_EXECUTE_SIGNALS=true`。恢复调度属改变系统行为，需用户确认时间点与是否推群后再做。
