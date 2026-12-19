# wb-realtime-signal 调度链（2026-12-13 入库）

QTS 实时信号管线的 launchd 调度链。**仓库里是源，内置盘是部署副本**——
`~/.workbuddy` 与 `~/WorkBuddy` 都是 `/Volumes/ZHITAI` 的软链，SSD 掉线时软链
目标消失，launchd 会 ENOENT 而静默停摆，所以运行副本必须放内置盘。

## 文件

| 仓库源（版本控制） | 部署副本（运行位置） |
|---|---|
| `scripts/deploy/wb-realtime-signal-launcher.py` | `~/.local/bin/wb-realtime-signal-launcher.py` |
| `scripts/deploy/com.user.wb-realtime-signal.plist` | `~/Library/LaunchAgents/com.user.wb-realtime-signal.plist` |
| `scripts/deploy/install-wb-realtime-signal.sh` | （安装器本身不部署） |

## 部署 / 同步

```bash
bash scripts/deploy/install-wb-realtime-signal.sh
```

安装器先检查 launcher 的 Python 语法和 plist 的 `plutil -lint` 结果。两者都通过后才更新部署副本；任一校验失败均不改原副本。两次安装不是跨文件原子事务，遇到写盘错误应核对两份副本后重试。安装器不调用 launchctl。

只改 launcher 时，下次启动会读取新脚本；`kickstart` 仅启动已注册任务，**不重载 plist**。若改了 plist，在获准的维护窗口对已载入任务先 `launchctl bootout gui/$(id -u)/com.user.wb-realtime-signal`，再 `launchctl bootstrap gui/$(id -u) "$HOME/Library/LaunchAgents/com.user.wb-realtime-signal.plist"`（未注册仅需 bootstrap）；用 `launchctl print gui/$(id -u)/com.user.wb-realtime-signal` 核对加载结果。

## 设计要点

- **launcher python 路径用 `envs/default/bin/python3`**，它是稳定软链
  （→ `versions/3.13.12/bin/python3`，与旧写死路径同一二进制）。**不要**用
  `versions/current` —— `current` 只是版本号文本文件（内容 `3.13.12`），
  拼成路径会报 `Not a directory`。
- **TCC 授权链**：launcher 由已授权的 binaries python 运行 → 派生子进程
  `/bin/bash realtime_pipeline.sh` 继承授权 → 内部再派生工具读外置卷不 EPERM
  （与 `claw-script-runner.py` / `lark-cli-sync` 同款模式）。
- **交易日判据 fail-closed**：先跑 `is_trading_day.py`（Claw `.workbuddy/scripts/`），
  rc=0 交易日 / rc=1 且输出含「非交易日」跳过 / rc=2 日历异常 fail-closed 不误跑 /
  其余 rc≠0 记 stderr 尾 300 字符后 fail-closed。`TimeoutExpired`/`OSError` 两处均已捕获。
- **日志轮转**：launcher 日志 `~/.agent-autoloop/logs/wb-realtime-signal.log`
  超过 2 MiB 自动保留一份 `.log.1`（M4 修复项）。launchd 的
  `StandardOut/ErrorPath` 日志不在 launcher 控制内。
- **无参分支（勿回退）**：launcher 不传 `--auto`/`--stocks`，让容器内
  `build_stock_list` 全量读取 portfolio + watchlist，`claw_sources` 双路均可观测；
  `--auto` 会转成 `--stocks` 使 watchlist 变 `not_read`，观测口径丢失半边
  （2026-12-13 实测确认）。
- **调度时点**：`StartCalendarInterval` Weekday 1–5 × {09:42, 13:10}，避开
  09:25-09:40 / 15:40-16:55 波动窗口；`RunAtLoad=false`。
- **休眠与唤醒**：休眠时错过的 `StartCalendarInterval` 可在唤醒后触发；若错过多个时点，launchd 可以合并为一次，不保证逐个重放。核对睡眠/唤醒记录、启动时间、日志及产物，区分按时运行、唤醒补触发、合并和确无报告。人工补跑另记，不记为原时点自动样本。

## 观测与回滚

- 观测手册：`docs/P0-3-observation.md`（首周按路统计，12-14 起，12-22 收官）。
- 回滚：`launchctl bootout gui/$(id -u)/com.user.wb-realtime-signal`；
  旧部署副本备份于 `~/.local/bin/*.bak-*` / `~/Library/LaunchAgents/*.bak-*`。

---

# qts-data-canary 数据源金丝雀调度（4-5，2026-12-19 入库）

独立于被监控服务的数据源探针：`scripts/canary_data_sources.py`（`tencent_quote`
直连腾讯行情、`db_daily_quote` 直连 Postgres 查 `daily_quote` 应入库交易日）。
父进程为每个探针起独立子进程并施加硬超时，任何失败 → 非零退出 +（存在
`FEISHU_WEBHOOK` 时）飞书文本告警。**不调用 strategy-service 的 HTTP 接口**。

## 文件

| 仓库源（版本控制） | 部署副本（运行位置） |
|---|---|
| `scripts/deploy/qts-data-canary-launcher.py` | `~/.local/bin/qts-data-canary-launcher.py` |
| `scripts/deploy/com.user.qts-data-canary.plist` | `~/Library/LaunchAgents/com.user.qts-data-canary.plist` |
| `scripts/deploy/install-qts-data-canary.sh` | （安装器本身不部署） |

启动器从 QTS 根 `.env` **只读白名单键**（`DATABASE_URL` / `CANARY_DATABASE_URL` /
`FEISHU_WEBHOOK`）注入子进程环境，日志写 `~/.agent-autoloop/logs/qts-data-canary.log`
（>2 MiB 轮转 `.log.1`），不记录任何凭据值；探针错误信息里的 `://user:pass@`
由 `scripts/canary_data_sources.py` 统一脱敏为 `://***@`。

## 调度时点

`StartCalendarInterval` Weekday 1–5 × {09:50, 18:30}（`RunAtLoad=false`）：

- **09:50**：交易时段内验证腾讯行情源可用，且上一交易日 `daily_quote` 已入库；
- **18:30**：`DB_READY_TIME=18:00` 之后验证当日（或最近交易日）`daily_quote` 已入库。

非交易日/节假日运行 `expected_latest_trade_date` 会回退到最近交易日（按
`shared/trading_calendar` 排除周末与 2026 休市表），不会误报。

## 部署 / 同步

```bash
bash scripts/deploy/install-qts-data-canary.sh
```

安装器先检查 launcher 的 Python 语法和 plist 的 `plutil -lint`，两者都通过才更新
部署副本；不调用 launchctl。载入/重载方式同 wb-realtime-signal：

```bash
launchctl bootout gui/$(id -u)/com.user.qts-data-canary 2>/dev/null || true
launchctl bootstrap gui/$(id -u) "$HOME/Library/LaunchAgents/com.user.qts-data-canary.plist"
launchctl print gui/$(id -u)/com.user.qts-data-canary | head -20
```

## 手工运行与回滚

```bash
# 手工跑（从仓库根；需要 .env 的 DATABASE_URL）
python3 scripts/canary_data_sources.py --timeout 20
python3 scripts/canary_data_sources.py --probes tencent_quote --timeout 15 --json --no-alert
# 部署副本（读取 .env 白名单键）
python3 ~/.local/bin/qts-data-canary-launcher.py --no-alert --json
```

- 回滚：`launchctl bootout gui/$(id -u)/com.user.qts-data-canary`；
  删除 `~/.local/bin/qts-data-canary-launcher.py` 与
  `~/Library/LaunchAgents/com.user.qts-data-canary.plist` 即完全移除。
