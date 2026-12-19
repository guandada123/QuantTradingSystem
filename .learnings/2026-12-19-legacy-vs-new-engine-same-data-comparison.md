# 历史回测旧 vs 新引擎对照：git archive + 隔离子进程；bandit 禁 extractall fallback（2026-12-19）

## 背景

5-6 要求在同一份行情数据上量化口径修复（#133–#151 指标修复、A2/A3）前后的回测差异。旧引擎代码已不在 main；
若只比较 DB 旧结果，会混入数据源（外部抓取不可复现）差异，无法归因。

## 做法

- `git archive <rev> strategy-service` → 内存 tar → 临时目录（不 checkout、不改工作树），在隔离子进程里跑旧引擎。
- 主脚本顶层只 import 标准库；`--legacy-worker` 分支在子进程里 `sys.path.insert(0, legacy_dir)`、
  `sys.path.append(repo_root)`（供 `shared`）、`os.chdir(legacy_dir)` 后再 `import services.backtest_engine_v2`，产出 JSON；
  主进程进程内跑当前引擎。两边输入同一份 bars JSON。
- 两版均传 `strategy_params={策略: {}}`（阻止引擎自动注入个股参数）→ 差异只来自引擎/指标口径。
- 初始资金 1,000,000：600519.SH 1 手≈17 万，10 万本金买不起 1 手 → 该标的全策略 0 成交（会被误判为“无信号”）。

## 坑

- `tar.extractall(dest_dir)` 的 Python<3.12 fallback（即使带 `# noqa: S202`）被 bandit B202 判 HIGH →
  CI quality-gate 阻断；`# noqa` 对 bandit 无效。改为逐 member 校验路径（`resolve()` + 前缀检查）+
  `tar.extractfile(member).read()` 写出。
- 脚本间导入用文件名（`import recompute_backtest_baseline`）并把脚本目录插入 `sys.path`；
  `from scripts.xxx` 会被根 repo 的 `scripts/` 常规包抢占（namespace package 输给 regular package）。

## 验证

- 4 标的 × 12 策略共 48 格：本地 `--bars-json` 与 `docker exec quant-strategy ... --from-db` 逐字段一致（mismatch=0）；
  `fe1aff5`（指标修复前）与 `0000db7`（指标修复后、A2/A3 前）两个旧 rev 均成功跑完。
- 对应 PR #186；文档 `docs/backtest-recompute-2026-12-19.md`。
