"""ReportService 摘要 mixin：生成每日 brief JSON 并落盘/落库。"""

import logging
from typing import Any

from ..report_instruments import TRADABLE_BOARDS, classify_board
from .contracts import _ReportServiceContract

logger = logging.getLogger(__name__)


class _BriefMixin(_ReportServiceContract):
    """每日摘要 brief 生成"""

    def generate_daily_brief(
        self, output_path: str = "/tmp/qts_daily_brief.json"
    ) -> dict[str, Any]:
        """生成日报摘要 JSON，供晚报 / 外部系统消费 — 含 WF 验证标记

        与 generate_daily_report() 的唯一区别：跑完整日报后提取 Top 5 + 汇总，
        写入 JSON 文件，返回同样结构。避免晚报重复跑 33825 次回测。

        Args:
            output_path: 输出 JSON 文件路径，默认 /tmp/qts_daily_brief.json

        Returns:
            {"status": "ok"/"error", "path": ..., "brief": {...}}
        """
        import json as _json
        from datetime import date as _date
        from datetime import datetime as _dt

        try:
            target = _date.today().isoformat()
            report = self.generate_daily_report(target)

            top5 = report.get("top_strategies", [])[:5]
            wf = report.get("wf_validated", {})
            summary = report.get("summary", {})

            # 2026-09-04 加: 数据时效标注。
            # daily_quote 灌库自 09-02 起中断(09-02/09-03 各仅 44 行, 09-04 无数据),
            # 而 data_fetcher 新鲜度检查只看 MAX(trade_date)=09-03 就判"可用",
            # 导致 report_date=09-04 的回测实际跑在截止 09-01 的数据上, 且全程静默。
            # 这里把"最后一个数据完整的交易日"写进 brief, 让下游无法误报为当日结论。
            try:
                _data_meta = self._probe_data_freshness()
                summary["data_as_of"] = _data_meta["data_as_of"]
                summary["data_stale"] = _data_meta["data_stale"]
                summary["incomplete_sessions"] = _data_meta["incomplete_sessions"]
                if _data_meta["data_stale"]:
                    logger.warning(
                        f"[Brief] ⚠️ 数据滞后: 回测数据截至 {_data_meta['data_as_of']}, "
                        f"report_date={target}; 不完整交易日={_data_meta['incomplete_sessions']}"
                    )
            except Exception as _e:  # noqa: BLE001
                logger.warning(f"[Brief] 数据时效探测失败(不影响出报): {_e}")

            # Q2(08-04): 最少交易笔数过滤 — 防单笔/双笔 win=100% 虚高策略被晚报/外部系统引用
            # 规则: 首选 ≥5 笔; 不足 3 条时降级 ≥3 笔; 仍空则保底原 top5（低样本标记延后到 WF 标注之后，防覆盖）
            _MIN_TRADES = 5
            _MIN_TRADES_FALLBACK = 3
            top5 = [e for e in top5 if e.get("total_trades", 0) >= _MIN_TRADES]
            if len(top5) < 3:
                top5 = [
                    e
                    for e in report.get("top_strategies", [])[:5]
                    if e.get("total_trades", 0) >= _MIN_TRADES_FALLBACK
                ]
            low_sample = len(top5) < 5
            _fallback_low_sample = False
            if not top5:
                top5 = report.get("top_strategies", [])[:5]
                _fallback_low_sample = True

            # Top 5 每条附 WF 稳定性标记
            for entry in top5:
                key = f"{entry['ts_code']}|{entry['strategy']}"
                wf_data = wf.get(key, {})
                entry["wf_stability"] = wf_data.get("stability")
                entry["wf_overfit_ratio"] = wf_data.get("overfit_ratio")
                # 判可信的唯一口径（2026-09-04 修复：原为 `ratio > 0.2`，
                # 与 wf_passed 的 `<= 0.2` 正好相反，同一份数据两种结论）
                if self._wf_is_trustworthy(wf_data):
                    entry["wf_label"] = "✅ 可信"
                elif wf_data.get("stability") is not None:
                    entry["wf_label"] = "⚠️ 样本外劣化"
                else:
                    entry["wf_label"] = "⚪ 未验证"
                # 板块标注（2026-09-04）：创业板规则冲突的解法——不过滤、只标注，
                # 让实盘口径（USER.md 仅主板/中小板）与模拟盘口径
                # （sim_trade.py 07-29 已放开创业板）各自消费，互不毁伤。
                entry["board"] = classify_board(entry["ts_code"])

            # 低样本保底标记（必须在 WF 标注之后，否则被覆盖）
            if _fallback_low_sample:
                for entry in top5:
                    entry["wf_label"] = "⚠️ 低样本"

            # 极端市场日检测：WF 全部失败且 OF 普遍为负 → 不是策略问题，是市场反转
            of_values = [
                e["wf_overfit_ratio"] for e in top5 if e.get("wf_overfit_ratio") is not None
            ]
            extreme_day = (
                summary.get("wf_passed", 0) == 0
                and len(of_values) >= 3
                and all(v < 0 for v in of_values)
            )
            if extreme_day:
                for entry in top5:
                    # ⚠️ 2026-09-04 修复：原比对 `"⚠️ 过拟合"`，但该标签已改名为
                    # `"⚠️ 样本外劣化"` → 这个分支变成了永不触发的死代码。
                    # 标签改名时必须同步改这里（已加守卫测试）。
                    if entry.get("wf_label") == "⚠️ 样本外劣化":
                        entry["wf_label"] = "🌪️ 极端日"

            # 非（主板/中小板）条数：实盘口径不能买，但模拟盘可以，故只统计不剔除
            _non_mainboard = [e["ts_code"] for e in top5 if e.get("board") not in TRADABLE_BOARDS]
            if _non_mainboard:
                summary["top5_non_mainboard"] = _non_mainboard
                logger.warning(
                    f"[Brief] ⚠️ Top5 含非主板标的 {len(_non_mainboard)}/{len(top5)}: "
                    f"{_non_mainboard}（实盘口径 USER.md 仅主板/中小板，模拟盘可用）"
                )

            brief = {
                "generated_at": _dt.now().isoformat(),
                "report_date": target,
                "summary": summary,
                "top5": top5,
                "flags": {
                    "extreme_day": extreme_day,
                    "low_sample": low_sample,
                    "min_trades_applied": True,
                },
            }

            # 2026-08-12: 原子写(tmp+os.replace), 防写一半崩溃留残文件(跨项目共享文件, 巡检中枢会校验)
            import os as _os

            _tmp = output_path + ".tmp"
            with open(_tmp, "w", encoding="utf-8") as f:
                _json.dump(brief, f, ensure_ascii=False, indent=2, default=str)
            _os.replace(_tmp, output_path)

            # 2026-08-13 打通: brief 同步落库 PG(qts_daily_brief), Claw 服务直连读取,
            # 不再依赖 /tmp 文件桥接。落库失败仅告警不阻断(文件仍是兜底)。
            try:
                from models.database import get_db_session
                from sqlalchemy import text as _text

                with get_db_session() as db:
                    db.execute(
                        _text(
                            """
                            INSERT INTO qts_daily_brief
                                (report_date, brief, created_at)
                            VALUES (:report_date, :brief, NOW())
                            ON CONFLICT (report_date)
                            DO UPDATE SET brief = EXCLUDED.brief, created_at = NOW()
                            """
                        ),
                        {
                            "report_date": target,
                            "brief": _json.dumps(brief, ensure_ascii=False, default=str),
                        },
                    )
                    db.commit()  # 2026-08-13 hotfix: get_db_session 不自动 commit，缺此句 INSERT 被回滚
                logger.info(f"[Brief] 已落库 PG qts_daily_brief ({target})")
            except Exception as _e:  # noqa: BLE001
                logger.warning(f"[Brief] PG 落库失败(文件仍有效): {_e}")

            logger.info(
                f"[Brief] 日报摘要已写入 {output_path} "
                f"(回测{summary.get('total_backtests', 0)}次, "
                f"Top1={top5[0]['strategy'] if top5 else 'N/A'})"
            )

            return {"status": "ok", "path": output_path, "brief": brief}
        except Exception as e:
            logger.error(f"[Brief] 生成失败: {e}")
            return {"status": "error", "path": output_path, "error": str(e)}
