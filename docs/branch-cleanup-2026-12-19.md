# 远端 fix/* 分支清理记录（6-1，2026-12-19）

**范围：** 仅远端 `fix/*` 分支（共 37 个），用于清理 2026-12 修复批次已被 main 吸收的分支。
**保留（本项不做）：** 10 个 dependabot 分支（对应 #64/#70–#77 的 open PR 与已关的 #78，6-2 单独处置）；
`refactor/*`、`audit/*`、`chore/*`、`data/*`、`release/*` 等已合并历史分支不在 6-1 范围，保留不动；
当前打开的 PR 分支（如 `feat/backtest-recompute` #186）保留。

## 1. 删除前备份

- 本地引用备份（不推送）：`refs/backup/2026-12-19/fix/<name>`（37 个，`git for-each-ref refs/backup/2026-12-19/` 可查）。
- 备份引用名 = 远端分支名（`fix/<name>`）原样加前缀；tip sha 见下表。恢复示例：
  `git push origin refs/backup/2026-12-19/fix/adx-wilder:refs/heads/fix/adx-wilder`。
- 仓库内原本没有 `refs/remotes/origin/pr78` 等审计引用（`git show-ref` 未找到），故不涉及保留。

## 2. 核对（删除前，基于 `origin/main` = 5f0eaaf）

| 类别 | 数量 | 判据 | 结论 |
|---|---|---|---|
| 已在 main 祖先 | 24 | `git merge-base --is-ancestor origin/fix/<x> origin/main` 返回 0 | 可删（提交在 main 历史内） |
| patch-id 已被吸收 | 12 | 非祖先；`git cherry origin/main origin/fix/<x>` 输出全部为 `-` | 可删（补丁等价已合入 main） |
| 需核对（`fix/wf-window-param-validation`） | 1 | 2 个提交未按 patch-id 吸收 | 可删：main #149 `57977c6` 为同 2 提交 squash；4 个改动文件在 main 内容一致（`.learnings/2026-12-17-wf-window-param-zero-guard.md`、`strategy-service/api/backtest_v2/schemas.py`、`strategy-service/services/backtest_engine_v2/walk_forward.py`、测试类 `TestWalkForwardWindowParamGuard`） |

合计 37 = 24 + 12 + 1。

## 3. 删除执行记录

- **2026-12-19**：执行 `git for-each-ref --format='%(refname:short)' refs/remotes/origin/fix/ | sed 's#^origin/##' | xargs git push origin --delete` → 37 个远端分支全部 `[deleted]`。
- 删除后验证：`git ls-remote --heads origin 'refs/heads/fix/*' | wc -l` = **0**；`git ls-remote --heads origin 'refs/heads/dependabot/*' | wc -l` = **10**（未动）；`git fetch --prune origin` 后 `git for-each-ref refs/remotes/origin/fix/` = 0；`git for-each-ref refs/backup/2026-12-19/ | wc -l` = **37**（本地备份引用保留）。
- 未删除（按范围保留）：`dependabot/*` 10、`refactor/*` / `audit/*` / `chore/*` / `data/*` / `release/*` 等其它已合并历史分支、open PR 分支。

## 4. 删除前清单（37 个）

### 4.1 已在 main 祖先（24）

| 分支 | tip sha | 最后提交日 | 与 main 关系 | 提交数 | 末次提交主题 |
| `fix/adx-wilder` | `0147d37` | 2026-12-17 | merged_ancestor | 0 | fix(adx): 修正 Wilder 平滑/首值口径并消除短数据越界；market_regime 复用同一实现 |
| `fix/ai-scheduler-auth-quotes` | `d838166` | 2026-12-16 | merged_ancestor | 0 | fix(ai-scheduler): 调用策略服务补 X-API-Key 鉴权；复盘行情改走 /api/v1/stocks/realtime |
| `fix/ai-scheduler-scan-endpoint` | `f83fb7c` | 2026-12-16 | merged_ancestor | 0 | fix(ai-scheduler): 选股扫描改调存在的 /api/v1/ai/scan 并校验业务 success |
| `fix/alert-exemptions-validation` | `d8da90f` | 2026-12-16 | merged_ancestor | 0 | fix(alert-exemptions): 豁免配置改为严格 fail-closed 解析并补回归测试 |
| `fix/auth-jwt-pyjwt-migration` | `e6646c3` | 2026-10-13 | merged_ancestor | 0 | fix(ci): gitleaks allowlist 契约 helper 的 dev 占位符引用（质量门 5 连红根因） |
| `fix/chaos-test-duplicate-defs` | `b8a70b0` | 2026-12-16 | merged_ancestor | 0 | fix(chaos-test): 删除 __main__ 守卫后的重复定义并补结构回归测试 |
| `fix/dashboard-execution-compat` | `d550d0e` | 2026-12-16 | merged_ancestor | 0 | chore(build): 用 build.sh 重新生成 dashboard/dist/app.spa.js |
| `fix/data-quality-date-parse` | `0d339bb` | 2026-12-17 | merged_ancestor | 0 | refactor(data-quality): 定时任务复用 DataQualityMonitor.run_check 单一真源 |
| `fix/execution-lifespan-db-check` | `59681b7` | 2026-12-16 | merged_ancestor | 0 | fix(execution): 修复 lifespan 数据库自检误用 get_db_session generator |
| `fix/feishu-alert-services-response` | `d2720cb` | 2026-12-16 | merged_ancestor | 0 | fix(feishu-alert): strategy/ai-scheduler 告警服务校验飞书业务 code，拒绝 HTTP 200 假成功 |
| `fix/feishu-webhook-response` | `752ee82` | 2026-12-16 | merged_ancestor | 0 | fix(feishu-webhook): 校验飞书响应业务 code，拒绝 HTTP 200 假成功并失败上抛 |
| `fix/health-test-alert-honesty` | `b2ca836` | 2026-12-16 | merged_ancestor | 0 | fix(alert): 健康监控测试告警端点如实返回，不再假报已发送 |
| `fix/k8s-postgres-init-configmap` | `d6f2876` | 2026-12-16 | merged_ancestor | 0 | fix(k8s): 移除覆盖真 init.sql 的占位 ConfigMap，deploy.sh 缺 init.sql 时 fail-closed |
| `fix/live-pipeline-suffix` | `331c2a0` | 2026-12-16 | merged_ancestor | 0 | fix(live-pipeline): 统一股票代码后缀规范化并修复北交所代码映射 |
| `fix/ma-short-input` | `062e2f1` | 2026-12-17 | merged_ancestor | 0 | fix(indicators): MA/VolumeMA/Bollinger 短输入返回等长 NaN 列表 |
| `fix/obv-divergence` | `c5e941f` | 2026-12-17 | merged_ancestor | 0 | fix(obv): 底部背离条件方向修正，按 OBV 是否创新低/新高判定背离 |
| `fix/rsi-lookahead` | `240fb99` | 2026-12-17 | merged_ancestor | 0 | fix(indicator): RSI 输出对齐当日且去除未来函数；标量 RSI 复用 canonical Wilder |
| `fix/signal-execute-honesty` | `0c77393` | 2026-12-17 | merged_ancestor | 0 | fix(execution-signal): /signal-execute 失败如实返回 success=false 且告警不误报成功 |
| `fix/stock-name-thread-safety` | `6c891c7` | 2026-12-16 | merged_ancestor | 0 | fix(stock-name): 修复懒加载竞态，避免并发请求在加载途中拿到空名称 |
| `fix/tencent-symbol-bj` | `76ab3e3` | 2026-12-16 | merged_ancestor | 0 | Merge remote-tracking branch 'origin/main' into fix/tencent-symbol-bj |
| `fix/trade-pnl-buy-commission` | `f789840` | 2026-12-17 | merged_ancestor | 0 | fix(backtest): 回合盈亏纳入买入佣金，与现金账口径一致 |
| `fix/ts-code-normalization` | `4ccc133` | 2026-12-16 | merged_ancestor | 0 | fix(symbol): 统一 A 股代码规范化并修复 920xxx 北交所与多处后缀误判 |
| `fix/validate-k8s-external-secrets` | `b427dc5` | 2026-12-16 | merged_ancestor | 0 | fix(k8s): 校验器识别 deploy.sh 外部创建的 quant-secrets，消除 6 条误报 |
| `fix/vpb-confirm-lookahead` | `d42b757` | 2026-12-17 | merged_ancestor | 0 | fix(vpb): 确认型突破信号落在确认日，修复回填突破日导致的未来函数 |

### 4.2 patch-id 已被 main 吸收（12）

| 分支 | tip sha | 最后提交日 | 与 main 关系 | 提交数 | 末次提交主题 |
| `fix/atr-warmup` | `00aa6d9` | 2026-12-17 | patch_equivalent | 1 | fix(signals): VBM/VPB 复用共享 ATR 且预热期不再填 0 制造假波动扩张事件 |
| `fix/bbr-zero-band` | `20cbd16` | 2026-12-17 | patch_equivalent | 1 | fix(signals): 布林带零带宽（横盘/停牌回填）不再逐根发 SELL |
| `fix/bench-alpha-guard` | `21065bf` | 2026-12-17 | patch_equivalent | 1 | fix(performance): 无基准数据时 alpha/information_ratio 归零（不再用 annual_return-rf 充当 alph |
| `fix/combo-doc-default` | `c34e176` | 2026-12-18 | patch_equivalent | 1 | docs(signals): combo bbr_sell_factor 默认值文档改为 0.3（与代码一致，数值不变） |
| `fix/finalize-eod-nav` | `1046622` | 2026-12-17 | patch_equivalent | 1 | fix(backtest): 期末强制清仓成本回写最后一日净值 |
| `fix/multi-strategy-conflict` | `7292bc0` | 2026-12-17 | patch_equivalent | 1 | fix(backtest): 多策略同日冲突信号置中性，消除策略顺序依赖 |
| `fix/nonpositive-period-bounds` | `0b71bc9` | 2026-12-17 | patch_equivalent | 1 | fix(indicators): period<=0 统一返回等长 NaN，KDJ 不再抛 ValueError |
| `fix/rsi-first-valid-day-cross` | `b295cf3` | 2026-12-18 | patch_equivalent | 1 | fix(rsi): 首个有效 RSI 日不再拿占位 50.0 当前值比较（假交叉） |
| `fix/run-single-config` | `e337649` | 2026-12-17 | patch_equivalent | 1 | fix(walk-forward): _run_single 临时引擎继承 enable_suspend_guard/risk_free_rate/regime |
| `fix/vpb-exit-prev-window-low` | `cb30d4b` | 2026-12-17 | patch_equivalent | 1 | fix(vpb): 持仓退出条件1 改用前一日窗口最低价（含当日的窗口最低在数学上不可达） |
| `fix/wf-grid-all-filtered-inf` | `f0c14f1` | 2026-12-17 | patch_equivalent | 1 | fix(walk-forward): 网格全部被过滤时 best_sharpe 归 0，不再输出 -inf 破坏 JSON |
| `fix/wf-zero-trade-sel` | `4e7db0c` | 2026-12-17 | patch_equivalent | 1 | fix(walk-forward): 网格搜索不再选中零成交组合；windows 补 train_return 字段 |

### 4.3 核对后确认已吸收（1）

| 分支 | tip sha | 最后提交日 | 与 main 关系 | 提交数 | 末次提交主题 |
| `fix/wf-window-param-validation` | `97cced5` | 2026-12-17 | unmerged_commits | 2 | docs: add .learnings for wf window param guard |

## 5. 本地分支清理（2026-12-20，授权复核）

- 清理前本地共 **78** 个分支：`main` + 65 个已合并到 main（祖先，含 2 个本地 `dependabot/*` 历史分支与 `refactor/*`/`audit/*`/`chore/*`/`data/*`/`release/*` 等）+ 12 个非祖先（11 个 patch-id 已吸收，1 个 `fix/wf-window-param-validation` 已核对由 #149 `57977c6` squash 覆盖，见 §2/§4.3）。
- 删除前核对：12/12 非祖先分支的备份引用 `refs/backup/2026-12-19/<branch>` 与分支 tip sha 一致（`BACKUP_OK`）；65 个已合并分支提交均在 main 历史内（无需另备份）。
- 执行：`git branch -d`（已合并 65 个，不含 main）+ `git branch -D`（非祖先 12 个）→ 本地仅剩 `main`（78 → 1）。
- 清理后验证：`git branch` 仅 `main`；`git for-each-ref refs/backup --format='%(refname)' | wc -l` = **40**（37 fix + 2 stash + 1 worktree 备份引用完好）；`HEAD = 80a47ba`（未变，工作树干净）。
- 远端补清：6-1 之后外部合入并残留的 2 个远端 `fix/*` 分支（`fix/analyst-roe-akshare-1219` → `6ccd037`、`fix/roe-nan-and-shape-guards-20261220` → `4d99eaf`，均已在 main 历史内）已删除；`git ls-remote --heads origin 'refs/heads/fix/*'` = 0。
- 未动：远端 `dependabot/*` 6 个分支（Dependabot 管理，6-2 范围）。
