"""ReportService 生成 mixin：日报/周报/月报与每日复盘。"""

import logging
from datetime import date, datetime, timedelta
from typing import Any

from services.backtest_semantics import ENGINE_SEMANTICS_VERSION

from .constants import DEFAULT_STRATEGIES
from .contracts import _ReportServiceContract

logger = logging.getLogger(__name__)


class _GenerationMixin(_ReportServiceContract):
    """日报/周报/月报生成"""

    def generate_daily_report(
        self, target_date: str | None = None, strategies: list[str] | None = None
    ) -> dict[str, Any]:
        """
        生成日报：对每只股票运行所有策略回测，汇总排名

        Args:
            target_date: 回测截止日期，默认今天
            strategies: 策略列表，默认全部11个

        Returns:
            {
                "report_type": "daily",
                "report_date": "2026-06-09",
                "backtest_count": 25,
                "top_strategies": [...],
                "stock_ranking": [...],
                "summary": {...},
                "markdown": "...",
                "feishu_card": {...}
            }
        """
        target = target_date or date.today().isoformat()
        strategies = strategies or DEFAULT_STRATEGIES
        start_date = self._default_start_date("daily", target)

        all_results: list[dict[str, Any]] = []
        stock_ranking: list[dict[str, Any]] = []

        for ts_code in self.stock_pool:
            stock_results: list[dict[str, Any]] = []
            try:
                data = self._fetch_backtest_data(ts_code, start_date, target)
                if not data or len(data) < 60:
                    logger.warning(f"[Report] 数据不足 {ts_code}, 跳过")
                    continue

                from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine

                _REPORT_INITIAL_CASH = 30000.0
                engine = EnhancedBacktestEngine(
                    BacktestConfig(
                        initial_cash=_REPORT_INITIAL_CASH,
                        position_size=1.0,
                        max_positions=1,
                        enable_t1=True,  # ← 开 T+1，滤掉日内反转
                        enable_limit=True,  # ← 开涨跌停，涨停买不进
                    )
                )

                for strat in strategies:
                    try:
                        result = engine.run_single_stock(ts_code, strat, data)
                        final_value = round(_REPORT_INITIAL_CASH * (1 + result.total_return), 2)
                        entry = {
                            "ts_code": ts_code,
                            "strategy": strat,
                            "sharpe": round(result.sharpe_ratio, 3),
                            "total_return": round(result.total_return * 100, 2),
                            "max_drawdown": round(result.max_drawdown * 100, 2),
                            "win_rate": round(result.win_rate * 100, 1),
                            "total_trades": result.total_trades,
                            "final_value": final_value,
                        }
                        stock_results.append(entry)
                        all_results.append(entry)
                    except Exception as e:
                        logger.warning(f"[Report] 回测失败 {ts_code}/{strat}: {e}")

                # 股票排行：取该股票下最优夏普
                if stock_results:
                    best = max(stock_results, key=lambda x: x["sharpe"])
                    stock_ranking.append(
                        {
                            "ts_code": ts_code,
                            "best_strategy": best["strategy"],
                            "sharpe": best["sharpe"],
                            "return": best["total_return"],
                            "drawdown": best["max_drawdown"],
                        }
                    )

            except Exception as e:
                logger.error(f"[Report] 数据处理异常 {ts_code}: {e}")

        # 策略排名（初排 — 用于筛选进入 Walk-Forward 的 Top N）
        # ⚠️ 2026-09-04 修复：原实现 `sorted(all_results, key=sharpe)[:50]`，
        # 而 raw sharpe 最高的恰恰是 total_trades=1 的运气单（单笔 sharpe 可达 46，
        # 多笔的只有 4~5）→ WF 那 30 个名额**全被噪声占满**，
        # 真正够格的候选一个都没验证到（Top5 因此全标「⚪ 未验证」，wf_passed 长期 2~5）。
        initial_top = self._select_wf_candidates(all_results, limit=50)

        # ── Walk-Forward 验证（对初排 Top 30 跑滚动窗口，防过拟合）──
        wf_validated: dict[str, dict] = {}  # key: "ts_code|strategy"
        wf_candidates = initial_top[:30]

        from services.param_grids import get_daily_param_grid

        logger.info(f"[Report] Walk-Forward 验证 Top {len(wf_candidates)} 个候选")
        for entry in wf_candidates:
            ts_code = str(entry["ts_code"])
            strat = str(entry["strategy"])
            try:
                wf = engine.walk_forward(
                    ts_code,
                    strat,
                    train_days=120,  # 半年训练（减少窗口计算量）
                    test_days=90,  # 08-04 方案A：一个半月→一季度(30天窗口信号稀疏致stability虚低,90天提升窗口内信号数)
                    # 2026-12-17 修复：原 step_days=60 < test_days=90 → 测试窗彼此重叠 30 天，
                    # 而 overall_test_return 是各窗收益连乘 → 重叠段被重复计入（实测 480 根：
                    # 5 窗连乘 -0.1171，非重叠口径 -0.0697），wf_return 失真。
                    # 步长须 ≥ 测试窗（注释原意也是 ≥），改为 90。
                    step_days=90,  # 步长 = 测试窗（不重叠），数据 730 天窗口可支撑 4 个窗口
                    param_grid=get_daily_param_grid(strat),  # 精简网格（1-4 combos）
                )
                if wf.get("error"):
                    continue
                num_w = wf.get("num_windows", 0)
                if num_w < 2:
                    continue  # 数据不够走至少 2 个窗口

                # 稳定性：测试期盈利窗口占比
                profitable = sum(1 for w in wf["windows"] if w["test_return"] > 0)
                stability = profitable / num_w

                # 过拟合比率：测试夏普 / 训练夏普（均值）。
                # 1.0 = 样本外完全保持，负值 = 方向反转。判可信的门槛见
                # WF_MIN_OVERFIT_RATIO（0.5，即样本外至少保留一半表现）。
                of_ratio = wf.get("overfit_ratio", 0)

                wf_validated[f"{ts_code}|{strat}"] = {
                    "wf_return": round(wf["overall_test_return"] * 100, 2),
                    "stability": round(stability * 100, 1),
                    "overfit_ratio": round(of_ratio, 2),
                    "windows": num_w,
                }
            except Exception as e:
                logger.debug(f"[Report] Walk-Forward 失败 {ts_code}/{strat}: {e}")

        # 最终排名：Walk-Forward 验证过的优先（加权 = wf_return × stability），未验证的降权
        # ⚠️ 过拟合硬排除：样本外方向反转（overfit_ratio < 0）的直接剔除出排名。
        # 2026-09-04 修正判据：原为 `overfit_ratio > 0.2`，方向是反的 ——
        # 它剔除的是样本外保留最好的那批，却留下方向反转的。详见 _is_overfit。
        # 注意：以下统一用 rec 而非 e —— 本函数上文有 `except Exception as e`，
        # Python 在 except 块结束时会 del e，复用同名会让静态检查判为
        # "读取已删除变量"，也容易在重构时踩到真实的 NameError。
        def _is_overfit(rec: dict) -> bool:
            wf = wf_validated.get(f"{rec['ts_code']}|{rec['strategy']}")
            # ⚠️ 2026-09-04 修复：原判据 `ratio > 0.2` 是反的 —— 它把 ratio=0.9
            # （样本外保留了 90%，好）排除，却留下 ratio=-59（方向反转，坏）。
            # 改为只硬排除"样本外方向反转"的（ratio < 0）。
            #
            # 为什么不用 _wf_is_trustworthy（一刀切排除所有不达标的）：
            # 那会在"没有一条达标"的日子里把 30 条已验证的全排除，排名被未验证的
            # 单笔噪声填满 —— 与修复目的背道而驰。验证过但表现平平的
            # （0 <= ratio < 0.5）留在池里，仍优于 1 笔噪声。
            if not wf:  # 显式收窄：mypy 不会从 `bool(wf) and ...` 推出非 None
                return False
            return bool(wf.get("overfit_ratio", 0) < 0)  # .get() 是 Any → 包 bool 才符合返回类型

        # 过滤掉过拟合策略（审计 🟡2 修复：stock_ranking 也统一过滤，与注释一致）
        _rankable = [rec for rec in all_results if not _is_overfit(rec)]
        # 2026-09-04：排名口径提到类方法 _wf_rank_score 上（原先是这里的嵌套闭包，
        # 无法单测，两次判据反转都栽在测试盲区里）。语义不变。
        _ranked_all = sorted(
            _rankable, key=lambda r: self._wf_rank_score(r, wf_validated), reverse=True
        )

        # 2026-09-04 修复：Top 名单必须在**全量**候选里挑交易笔数够的，
        # 不能只从排名前 10 里筛 —— 够格的候选常排在几十名开外，原逻辑下
        # Top5 恒为单笔噪声（08-31~09-04 连续 5 天，trades 全为 1、win_rate 全 100%）。
        # 排序口径统一走 _rank_trades_first（笔数档位优先、档内比 rank_score），
        # 保证高档候选既排得进、也不会在放宽时被低档挤掉。
        top_strategies = self._rank_trades_first(
            _ranked_all, lambda r: self._wf_rank_score(r, wf_validated), 10
        )

        # stock_ranking 也按 WF 验证重排（使用 _rankable，过拟合已排除）
        stock_best: dict[str, dict] = {}
        for rec in _rankable:
            key = rec["ts_code"]
            if key not in stock_best or self._wf_rank_score(
                rec, wf_validated
            ) > self._wf_rank_score(stock_best[key], wf_validated):
                stock_best[key] = rec
        stock_ranking = []
        for ts_code, rec in sorted(
            stock_best.items(),
            key=lambda x: self._wf_rank_score(x[1], wf_validated),
            reverse=True,
        ):
            stock_ranking.append(
                {
                    "ts_code": ts_code,
                    "best_strategy": rec["strategy"],
                    "sharpe": rec["sharpe"],
                    "return": rec["total_return"],
                    "drawdown": rec["max_drawdown"],
                    "wf_return": wf_validated.get(f"{ts_code}|{rec['strategy']}", {}).get(
                        "wf_return"
                    ),
                    "stability": wf_validated.get(f"{ts_code}|{rec['strategy']}", {}).get(
                        "stability"
                    ),
                    "overfit_ratio": wf_validated.get(f"{ts_code}|{rec['strategy']}", {}).get(
                        "overfit_ratio"
                    ),
                }
            )

        # 汇总摘要
        wf_passed = len([w for w in wf_validated.values() if self._wf_is_trustworthy(w)])
        summary = {
            "total_backtests": len(all_results),
            "avg_sharpe": round(
                sum(r["sharpe"] for r in all_results) / max(len(all_results), 1), 3
            ),
            "avg_return": round(
                sum(r["total_return"] for r in all_results) / max(len(all_results), 1), 2
            ),
            "avg_win_rate": round(
                sum(r["win_rate"] for r in all_results) / max(len(all_results), 1), 1
            ),
            "positive_strategies": sum(1 for r in all_results if r["total_return"] > 0),
            "best_sharpe": top_strategies[0]["sharpe"] if top_strategies else 0,
            "wf_candidates": len(wf_candidates),
            "wf_passed": wf_passed,
            "engine_semantics_version": ENGINE_SEMANTICS_VERSION,
        }

        return {
            "report_type": "daily",
            "report_date": target,
            "backtest_count": len(all_results),
            "top_strategies": top_strategies,
            "stock_ranking": stock_ranking,
            "summary": summary,
            "wf_validated": wf_validated,
            "markdown": self._format_markdown(
                summary, top_strategies, stock_ranking, wf_validated, "日报"
            ),
            "feishu_card": self._format_feishu_card(
                summary, top_strategies, stock_ranking, wf_validated, "日报"
            ),
        }

    def generate_weekly_report(
        self, end_date: str | None = None, strategies: list[str] | None = None
    ) -> dict[str, Any]:
        """生成周报：汇总本周回测 + 策略排名 + 风险事件"""
        end = end_date or date.today().isoformat()
        start = (date.fromisoformat(end) - timedelta(days=7)).isoformat()
        strategies = strategies or DEFAULT_STRATEGIES

        # 用本周最后一天作为回测基准，标记为周报
        report = self.generate_daily_report(end, strategies)
        report["report_type"] = "weekly"
        report["report_date"] = f"{start} ~ {end}"
        report["markdown"] = self._format_markdown(
            report["summary"],
            report["top_strategies"],
            report["stock_ranking"],
            report.get("wf_validated", {}),
            "周报",
        )
        report["feishu_card"] = self._format_feishu_card(
            report["summary"],
            report["top_strategies"],
            report["stock_ranking"],
            report.get("wf_validated", {}),
            "周报",
        )
        return report

    def generate_monthly_report(
        self, year: int | None = None, month: int | None = None, strategies: list[str] | None = None
    ) -> dict[str, Any]:
        """生成月报：月回报率排名 + 参数优化趋势"""
        today = date.today()
        year = year or today.year
        month = month or today.month
        end_str = date(year, month, min(today.day, 28)).isoformat()
        start_str = date(year, month, 1).isoformat()
        strategies = strategies or DEFAULT_STRATEGIES

        report = self.generate_daily_report(end_str, strategies)
        report["report_type"] = "monthly"
        report["report_date"] = f"{year}-{month:02d}"
        report["markdown"] = self._format_markdown(
            report["summary"],
            report["top_strategies"],
            report["stock_ranking"],
            report.get("wf_validated", {}),
            "月报",
        )
        report["feishu_card"] = self._format_feishu_card(
            report["summary"],
            report["top_strategies"],
            report["stock_ranking"],
            report.get("wf_validated", {}),
            "月报",
        )
        return report

    async def generate_daily_review(self, target_date: str | None = None) -> dict:
        """
        生成每日 AI 复盘分析，供前端 review-analysis 页面消费。
        尝试基于真实回测数据生成摘要；失败则返回占位结构。
        """
        from datetime import date as date_cls
        from datetime import timedelta

        today = target_date or date_cls.today().isoformat()
        end = date_cls.fromisoformat(today)
        start = (end - timedelta(days=30)).isoformat()

        try:
            report = self.generate_daily_report(today)
            top = report.get("top_strategies", [])
            summary = report.get("summary", {})
            return {
                "review_date": today,
                "market_overview": f"基于 {len(self.stock_pool)} 支股票、{summary.get('total_backtests', 0)} 次回测的分析摘要。",
                "key_observations": report.get("markdown", "").split("\n")[:10],
                "risk_warnings": "请注意：量化策略存在历史不代表未来的风险，请结合实际市场情况操作。",
                "strategy_performance": {
                    "months": [today[:7]],
                    "series": [
                        {
                            "name": s.get("strategy", "策略"),
                            "data": [round(s.get("avg_return", 0), 4)],
                        }
                        for s in top[:3]
                    ],
                },
                "top_strategy": top[0] if top else None,
                "generated_at": datetime.now().isoformat(),
            }
        except Exception as e:
            logger.warning(f"[Review] 复盘数据生成失败 ({today}): {e}")
            raise
