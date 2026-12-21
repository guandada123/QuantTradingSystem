# Learnings INDEX — QuantTradingSystem

> ⚠️ **本文件由 `learnings_index.py` 自动生成，请勿手改**（改了会在下次生成时被覆盖）。
> 权威内容是 `.learnings/*.md` 正文；本文件只是**派生视图**。
> ⚠️ 手工维护的 `LEARNINGS.md` 里的**浓缩条目不在本表内**（它已停更，见其抬头说明）。
> 🔴 标题里的 `→R<n>` 是**升级当日**的 MEMORY.md 规则序号，规则层此后多次增删（含 2026-10-26 同族合并 103→91 条），编号已不可靠 —— 2026-10-26 实测：指针所指规则与正文的词面重合中位数 0.00，仅 1/59 指中最佳匹配。**请按规则文本/关键词检索，勿按编号取规则。**
> 生成时间：2026-12-21 12:41　｜　条目数：**51**

- **按类型**：silent-failure×2　数据完整性×1　false-positive×1　false-negative / environment-boundary×1　（另有 46 条未标注该字段）
- **按等级**：P0×2　P1×2　P2×1　🔴 数据完整性×1　（另有 45 条未标注该字段）

| 日期 | 标题 | 等级 | 类型 | 状态 | 文件 |
|---|---|---|---|---|---|
| 2026-12-21 | daily_quote 的 volume/amount 随写入源混用三种单位：VWM 量能条件在换源日 100 倍跳变（2026-12-21） | P0 | 数据完整性（silent-failure） | 已修复（2026-12-21） | `2026-12-21-daily-quote-volume-unit-mixed.md` |
| 2026-12-20 | pandas-ta 硬钉 numba==0.61.2 锁死 pandas 3 / technical 1.8：先核实业务零引用再移除（2026-12-20） | — | — | — | `2026-12-20-pandas-ta-numba-pin-blocked-pandas3.md` |
| 2026-12-20 | PostgreSQL ALTER COLUMN TYPE 被依赖视图阻塞：先删视图、改列、按原定义重建（2026-12-20） | — | — | — | `2026-12-20-alter-column-type-blocked-by-view.md` |
| 2026-12-19 | 历史回测旧 vs 新引擎对照：git archive + 隔离子进程；bandit 禁 extractall fallback（2026-12-19） | — | — | — | `2026-12-19-legacy-vs-new-engine-same-data-comparison.md` |
| 2026-12-19 | 2-1 全闭包 pin 后，Dependabot 单文件 PR 无法直接合入（2026-12-19） | — | — | — | `2026-12-19-dependabot-single-file-pins-conflict-after-closure.md` |
| 2026-12-19 | akshare 1.20.81 移除了指数/历史旧接口名，需改用 index_zh_* 与 stock_zh_a_hist_em（2026-12-19） | — | — | — | `2026-12-19-akshare-1.20.81-renamed-index-history-apis.md` |
| 2026-12-18 | 执行回执契约：拒单与空响应曾被判成功（2026-12-18） | — | — | — | `2026-12-18-execution-reply-contract.md` |
| 2026-12-17 | Walk-Forward：零成交组合靠 sharpe=0 挤掉真交易组合，且 train_return 从未返回（2026-12-17） | — | — | — | `2026-12-17-wf-zero-trade-selected-and-train-return-missing.md` |
| 2026-12-17 | Walk-Forward 窗口参数无范围校验 → step_days=0 除零 / 负值 IndexError（2026-12-17） | — | — | — | `2026-12-17-wf-window-param-zero-guard.md` |
| 2026-12-17 | Walk-Forward 测试窗重叠 → overall_test_return 把重叠段重复计入（2026-12-17） | — | — | — | `2026-12-17-wf-overlap-test-windows.md` |
| 2026-12-17 | Walk-Forward 网格全被过滤时返回 -inf → API 输出非法 JSON（2026-12-17） | — | — | — | `2026-12-17-wf-grid-all-filtered-inf.md` |
| 2026-12-17 | VPB 持仓退出条件1「跌破前N日最低价」用含当日窗口 → 数学上不可达（2026-12-17） | — | — | — | `2026-12-17-vpb-exit-prev-window-low.md` |
| 2026-12-17 | VPB 确认型突破回填信号导致未来函数（2026-12-17） | — | — | — | `2026-12-17-vpb-confirm-lookahead.md` |
| 2026-12-17 | 回合盈亏漏扣买入佣金（2026-12-17） | — | — | — | `2026-12-17-trade-pnl-buy-commission.md` |
| 2026-12-17 | `_run_single` 临时引擎漏传 8 个配置 → Walk-Forward 与主引擎口径漂移（2026-12-17） | — | — | — | `2026-12-17-run-single-drops-config.md` |
| 2026-12-17 | RSI 指标长度少 1 与未来函数（2026-12-17） | — | — | — | `2026-12-17-rsi-indicator-lookahead.md` |
| 2026-12-17 | RSI 信号首个有效日拿「占位 50.0」当前值比较 → 假交叉（2026-12-17） | — | — | — | `2026-12-17-rsi-first-valid-day-false-cross.md` |
| 2026-12-17 | OBV 底部背离条件方向写反（2026-12-17） | — | — | — | `2026-12-17-obv-divergence-sign.md` |
| 2026-12-17 | period<=0 时各指标边界行为不一致，KDJ 直接崩溃（2026-12-17） | — | — | — | `2026-12-17-nonpositive-period-bounds.md` |
| 2026-12-17 | 无基准数据仍输出 alpha / information_ratio（2026-12-17） | — | — | — | `2026-12-17-no-benchmark-fake-alpha.md` |
| 2026-12-17 | 多策略同日信号「最后写入者胜」→ 结果依赖策略顺序（2026-12-17） | — | — | — | `2026-12-17-multi-strategy-signal-overwrite.md` |
| 2026-12-17 | 短输入时 MA/Bollinger 返回长度大于输入（2026-12-17） | — | — | — | `2026-12-17-ma-short-input-length.md` |
| 2026-12-17 | 期末强制清仓成本未回写最后一日净值（2026-12-17） | — | — | — | `2026-12-17-final-nav-missing-liquidation-cost.md` |
| 2026-12-17 | 数据质量定时任务静默 no-op 与重复指标源（2026-12-17） | — | — | — | `2026-12-17-data-quality-job-date-parse.md` |
| 2026-12-17 | combo 文档写 bbr_sell_factor「默认 0.5」而代码是 0.3（2026-12-17） | — | — | — | `2026-12-17-combo-doc-default-mismatch.md` |
| 2026-12-17 | 布林带零带宽 → 横盘段每根 K 线发 SELL（2026-12-17） | — | — | — | `2026-12-17-bollinger-zero-band-false-sell.md` |
| 2026-12-17 | VBM/VPB 的 ATR 预热期填 0 → 无波动扩张也会判「波动率扩张事件」（2026-12-17） | — | — | — | `2026-12-17-atr-warmup-zeros-fake-vol-event.md` |
| 2026-12-17 | ADX/DMI 实现口径错误与短数据越界（2026-12-17） | — | — | — | `2026-12-17-adx-wilder.md` |
| 2026-12-15 | 回归测试隔离与风控查询副作用 | — | — | — | `2026-12-15-risk-query-side-effects.md` |
| 2026-10-11 | ✅已升级(2026-10-11)→R75 —— 接线类静默失效三连 —— 对象式 import / 字段名不存在 / 无认证端口 | P1（功能从未执行、数据恒为 0、暴露面静默存在） | silent-failure（接线错误三种典型形态） | 均已修复 | `2026-10-11-wiring-silent-failure-trio.md` |
| 2026-10-11 | ✅已升级(2026-10-11)→R70 —— 重建镜像 = 依赖漂移 → 静默降级 → **服务对着错误的库读写**（四层掩蔽） | P0（服务实际读写 SQLite 而非生产 PG；健康检查/接口全部"正常"） | silent-failure（依赖漂移 + 裸 except 降级 + 下游类型错） | 已修复（显式驱动 + 降级留证 + URL 归一化），并新增回归测试 | `2026-10-11-rebuild-image-drifts-to-wrong-database.md` |
| 2026-10-11 | ✅已升级(2026-10-11)→R50 —— 做「负向验证」会在 CI 健康检查里**永久留一条假红** —— 删分支不够 | P2（不误伤数据；但会让巡检长期挂一条**无人能处置**的红灯） | false-positive（验证产物的生命周期没被当成问题看） | 验证分支已删；健康检查侧已加豁免（Claw `qts_pmf_health_guard.scan_ci`） | `2026-10-11-negative-verification-leaves-permanent-red.md` |
| 2026-10-11 | ✅已升级(2026-10-11)→R22 —— 备份校验把**宿主路径**塞进容器 → 校验恒失败（假失败掩盖真失败） | P1（备份系统可信度；且「恒红」会让真失败淹没在噪音里） | false-negative / environment-boundary | 已修复（改为 `docker cp` 进容器再校验；新建每日备份自动化） | `2026-10-11-backup-verify-false-negative-host-path.md` |
| 2026-09-04 | WF（Walk-Forward）判据四处漂移，同一份数据得出相反结论 | — | — | — | `2026-09-04-wf-criteria-drifted-four-ways.md` |
| 2026-09-04 | Top5 连续 5 天全是单笔噪声：根因是回测窗口太短 + 挑选只在前 10 名里做 | — | — | — | `2026-09-04-top5-single-trade-noise-short-window.md` |
| 2026-09-04 | 灌库任务截断后「MAX(trade_date) 仍然说数据是最新的」：三处新鲜度检查全部被骗过 | — | — | — | `2026-09-04-max-trade-date-hides-truncated-ingest.md` |
| 2026-09-04 | 间接统计探针的系统性误报：不要用 vol/MA(均值) 判"快照污染" | — | — | — | `2026-09-04-indirect-statistical-probe-false-positives.md` |
| 2026-09-04 | 定级数据问题前先查下游消费方：不然会修错地方、加错调度 | — | — | — | `2026-09-04-check-blast-radius-before-escalating-fix.md` |
| 2026-09-03 | 盘中快照被永久固化 —— "结构合法"不等于"数值正确" | 🔴 数据完整性（影响回测输入正确性） | — | 已修复（脚本加 `--refresh` + 3072 行已刷新） | `2026-09-03-intraday-snapshot-frozen-as-daily-bar.md` |
| 2026-09-02 | 2026-09-02 verification-guard-quietly-dead-two-ways | — | — | — | `2026-09-02-verification-guard-quietly-dead-two-ways.md` |
| 2026-09-02 | 判据里只要存在「每轮重置」的项，低频持续故障 100% 测不出来 | — | — | — | `2026-09-02-per-run-reset-in-criterion-blinds-low-rate-failures.md` |
| 2026-09-02 | 日志只配了一半：structlog 可用时 INFO 级全部静默丢失 | — | — | — | `2026-09-02-half-configured-logging-makes-monitor-invisible.md` |
| 2026-09-02 | 新鲜度检查量的是「容器运行时长」：写接口零调用，评分退化为 uptime 的纯函数 | — | — | — | `2026-09-02-freshness-measures-uptime-not-data.md` |
| 2026-09-02 | 修了「一处」不等于修了「一类」：验收口径倒挂让同款 bug 存活 4 天 | — | — | — | `2026-09-02-fix-one-instance-verify-whole-class.md` |
| 2026-09-02 | 把告警委托给别人，就必须先校验那个人还活着 | — | — | — | `2026-09-02-delegated-alert-without-liveness-check-goes-silent.md` |
| 2026-09-02 | 配置写了三处，代码一处都不读 —— 「配置被无视」比「配置写错」更隐蔽 | — | — | — | `2026-09-02-config-written-three-places-read-nowhere.md` |
| 2026-09-01 | 定时任务 24×7 空跑：交易时段守卫缺失 × cron 缺 day_of_week | — | — | — | `2026-09-01-scheduled-jobs-run-24x7-without-trading-hours-guard.md` |
| 2026-09-01 | Provider 吞掉限频异常 → 批量任务对超限源发起 4494 次无效调用 | — | — | — | `2026-09-01-provider-swallows-ratelimit-4494-useless-calls.md` |
| 2026-09-01 | 降级链熔断做成实例级：跨定时任务完全失效，每天白等 16.4 分钟 | — | — | — | `2026-09-01-instance-scoped-cooldown-crosses-no-task-boundary.md` |
| 2026-09-01 | 「默认通过」的统计口径让监控自我否定：评分 55/100 却报 通过 7/7 | — | — | — | `2026-09-01-default-true-makes-monitor-self-negating.md` |
| 2026-09-01 | QTS 全容器 UTC + 代码零时区保护：落库时间戳早 8 小时，凌晨日期会记成前一天 | — | — | — | `2026-09-01-container-utc-codes-zero-timezone-guard.md` |
