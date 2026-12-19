# 6-3 卫生清理记录（2026-12-19）

范围：2 个 2026-06 stash、陈旧 worktree `qts-refactor`、`docs/ARCHITECTURE.md` 旧路径。
不触碰生产副本；`qts-audit` 工作树保留（未做任何操作）。

## 1. 两个 2026-06 stash（已 drop，已备份）

| 原 stash | commit | 创建时间 | 原分支 / 基准 | 变更概要 | 备份引用 |
|---|---|---|---|---|---|
| `stash@{0}` | `34f708f007c27b1d1ad7a477bfa3b2d99f8d1e10` | 2026-06-19 19:44 +0800 | `fix/dashboard-top5` @ `b9eeffa` | 12 files, +5569/−77（`dashboard/build.sh`、`dashboard/dist/*`、`data/fetch_data.py`、`scripts/fetch_data.py`、`services/backtest_engine_v2.py`（旧扁平路径）、`services/param_grids.py`、`services/stock_vwm_params.json` 等） | `refs/backup/2026-12-19/stash/0` |
| `stash@{1}` | `c35f239a163569cb84323aa065cca36a727c410a` | 2026-06-19 12:06 +0800 | `fix/dashboard-top5` @ `ab75202` | 227 files, +2817/−1503（测试适配为主） | `refs/backup/2026-12-19/stash/1` |

- 背景：`fix/dashboard-top5` 工作线（2026-06 dashboard TOP5 审计）已合并；两个 stash 是当时的 WIP，
  与当前 0.3.1 版本 / 2.1 语义（backtest_engine_v2 拆包、服务 pin 闭包）不兼容，已搁置半年。
- 备份（本地引用，不推送）：`git update-ref refs/backup/2026-12-19/stash/0 34f708f...`、
  `refs/backup/2026-12-19/stash/1 c35f239...`；恢复示例：`git stash apply 34f708f...`
  （或 `git branch restore-stash-0 34f708f...`）。
- 执行：`git stash drop stash@{1}` → `git stash drop stash@{0}`；验证 `git stash list` 为空。

## 2. 陈旧 worktree `qts-refactor`

- 路径：`/Volumes/ZHITAI/WorkBuddy/2026-12-15-12-22-13/qts-refactor`；HEAD `191c0db`
  （`refactor/execution-services`，`refactor(connector): split MiniQMT connector ...`）。
- 核对：`git status --porcelain` 干净（仅 `.mypy_cache`/`.pytest_cache`/`.ruff_cache` 等 ignored 目录）；
  对应分支 `refactor/execution-services` 已是 `origin/main` 祖先（已合并）。
- 备份引用：`refs/backup/2026-12-19/worktree/qts-refactor` → `191c0db`。
- 执行：`git worktree remove /Volumes/ZHITAI/WorkBuddy/2026-12-15-12-22-13/qts-refactor`；
  验证 `git worktree list` 仅剩主工作树（`QuantTradingSystem`）与 `qts-audit`（保留，未动）。

## 3. `docs/ARCHITECTURE.md` 旧路径

- 第 36 行 `services/data_service.py` → `services/data_service/`（实际为包目录：`base.py` /
  `contracts.py` / `helpers.py` / `market.py` / `quotes.py` / `state.py`）。
- 第 37 行 `services/backtest/` → `services/backtest_engine_v2/`（V2 引擎；
  V1 `services/backtest_service.py` 文件头已标注「已废弃 — 仅向后兼容」）。

## 4. 验证

- `git stash list` → 空；`git worktree list` → 2 项（主工作树 + `qts-audit`）；
  `git for-each-ref refs/backup/2026-12-19/ | wc -l` → 40（37 fix + 2 stash + 1 worktree）。
- `rg "services/data_service.py|services/backtest/" docs/ARCHITECTURE.md` → 0 命中。
