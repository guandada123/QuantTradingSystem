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
