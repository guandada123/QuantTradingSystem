"""ReportService 格式化 mixin：Markdown 文本与飞书交互卡片。"""

from datetime import datetime
from typing import Any

from .contracts import _ReportServiceContract


class _FormattingMixin(_ReportServiceContract):
    """报告输出格式化"""

    def _format_markdown(
        self,
        summary: dict,
        top_strategies: list[dict],
        stock_ranking: list[dict],
        wf_validated: dict,
        report_label: str,
    ) -> str:
        """生成 Markdown 格式报告"""
        lines = [
            f"# 🔬 QuantTradingSystem {report_label}",
            f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "",
            "## 📊 绩效摘要",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 回测总数 | {summary['total_backtests']} |",
            f"| 平均夏普 | {summary['avg_sharpe']} |",
            f"| 平均收益率 | {summary['avg_return']}% |",
            f"| 平均胜率 | {summary['avg_win_rate']}% |",
            f"| 正收益策略 | {summary['positive_strategies']}/{summary['total_backtests']} |",
            "",
            "## 🏆 策略排名 Top5",
            "| 排名 | 策略 | 标的 | 夏普 | 收益率 | 最大回撤 | 胜率 |",
            "|------|------|------|------|--------|----------|------|",
        ]

        for i, s in enumerate(top_strategies[:5], 1):
            return_sign = "🔴" if s["total_return"] > 0 else "🟢"
            name = self._get_stock_name(s["ts_code"])
            label = f"{name}({s['ts_code']})" if name else s["ts_code"]
            lines.append(
                f"| {i} | {s['strategy']} | {label} | "
                f"{s['sharpe']} | {return_sign} {s['total_return']}% | "
                f"{s['max_drawdown']}% | {s['win_rate']}% |"
            )

        if stock_ranking:
            lines.append("")
            lines.append("## 📈 股票综合排名")
            lines.append("| 排名 | 标的 | 最优策略 | 夏普 | 收益率 |")
            lines.append("|------|------|----------|------|--------|")
            for i, s in enumerate(stock_ranking[:5], 1):
                name = self._get_stock_name(s["ts_code"])
                label = f"{name}({s['ts_code']})" if name else s["ts_code"]
                lines.append(
                    f"| {i} | {label} | {s['best_strategy']} | {s['sharpe']} | {s['return']}% |"
                )

        lines.append("")
        lines.append("---")
        lines.append("⚠️ 仅供参考，不构成投资建议 · 由 QuantTradingSystem 自动生成")

        return "\n".join(lines)

    def _format_feishu_card(
        self,
        summary: dict,
        top_strategies: list[dict],
        stock_ranking: list[dict],
        wf_validated: dict,
        report_label: str,
    ) -> dict[str, Any]:
        """生成飞书交互式卡片格式"""
        # 构建策略排名文本（含股票名称 + Walk-Forward 验证标记）
        rank_lines = []
        for i, s in enumerate(top_strategies[:5], 1):
            emoji = "🔴" if s["total_return"] > 0 else "🟢"
            name = self._get_stock_name(s["ts_code"])
            label = f"{name}({s['ts_code']})" if name else s["ts_code"]
            # Walk-Forward 标记
            wf_tag = ""
            wf_key = f"{s['ts_code']}|{s['strategy']}"
            if wf_validated.get(wf_key):
                wf = wf_validated[wf_key]
                wf_tag = f" | WF稳{wf['stability']}%"
                # 2026-09-04 修复：原为 `stability < 50 or overfit_ratio < 0.2`，
                # 与 wf_passed 的 `<= 0.2` 判"通过"自相矛盾（同一条既过拟合又通过）。
                # 统一走 _wf_is_trustworthy。
                if not self._wf_is_trustworthy(wf):
                    wf_tag += " ⚠️样本外劣化"
            elif len(s.get("ts_code", "")) > 0:
                wf_tag = " | ⚪未验证"
            rank_lines.append(
                f"{i}. **{s['strategy']}** @ {label} | "
                f"夏普 {s['sharpe']} | {emoji} {s['total_return']}% | 胜率 {s['win_rate']}%{wf_tag}"
            )

        # 构建股票排名文本（含 Walk-Forward 验证）
        stock_lines = []
        ranked_stocks = stock_ranking[:5]
        for s in ranked_stocks:
            name = self._get_stock_name(s["ts_code"])
            label = f"{name}({s['ts_code']})" if name else s["ts_code"]
            wf_tag = ""
            if s.get("stability") is not None and s.get("stability", 0) >= 50:
                wf_tag = f" WF稳{s['stability']}%"
            elif s.get("stability") is not None:
                wf_tag = f" ⚠️样本外不稳（稳{s['stability']}%）"
            stock_lines.append(
                f"• {label} → **{s['best_strategy']}**（夏普 {s['sharpe']}{wf_tag}）"
            )

        # 2026-12-25：Top5 与「股票综合排名」前 5 常是同一批标的（同序/同策略同夏普）
        # → 同一张卡里两段复读。同集时第二段只留一行指引，省 5 行；不同则照常两段都列。
        top_keys = {
            (str(s.get("ts_code", "")), str(s.get("strategy", ""))) for s in top_strategies[:5]
        }
        rank_keys = (
            {
                (str(s.get("ts_code", "")), str(s.get("best_strategy", "")))
                for s in stock_ranking[:5]
            }
            if stock_ranking
            else set()
        )
        duplicate_ranking = bool(stock_lines) and top_keys == rank_keys
        ranking_content = (
            "**📈 股票综合排名**：与上方 Top5 为同一批标的（策略/夏普一致），不重复列出"
            if duplicate_ranking
            else (
                "**📈 股票综合排名**\n" + "\n".join(stock_lines) if stock_lines else "暂无排名数据"
            )
        )

        # 2026-12-25：自定义机器人 webhook 同样支持卡片 JSON 2.0（官方
        # 「使用自定义机器人发送飞书卡片」示例即 schema 2.0 + body.elements）。
        # 2.0 下无 note/top-level elements：免责声明改灰色 markdown；config.summary
        # 作会话预览（发送前 send_backtest_report 会把它同步为最终标题）。
        card_title = f"🔬 QuantTradingSystem {report_label}"
        card = {
            "msg_type": "interactive",
            "card": {
                "schema": "2.0",
                "config": {
                    "update_multi": True,
                    "summary": {"content": card_title},
                },
                "header": {
                    "title": {"tag": "plain_text", "content": card_title},
                    "template": "blue",
                },
                "body": {
                    "elements": [
                        {
                            "tag": "markdown",
                            "content": f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                            f"**回测总数**: {summary['total_backtests']} | "
                            f"**平均夏普**: {summary['avg_sharpe']} | "
                            f"**正收益占比**: {summary['positive_strategies']}/{summary['total_backtests']}\n"
                            f"**Walk-Forward 验证**: Top {summary.get('wf_candidates', 0)} 候选，通过 {summary.get('wf_passed', 0)} 个",
                        },
                        {"tag": "hr"},
                        {
                            "tag": "markdown",
                            "content": "**🏆 策略 Top5**\n" + "\n".join(rank_lines),
                        },
                        {"tag": "hr"},
                        {"tag": "markdown", "content": ranking_content},
                        {"tag": "hr"},
                        {
                            "tag": "markdown",
                            "content": "<font color='grey'>⚠️ 仅供学习研究，不构成投资建议 · 由 QuantTradingSystem 自动生成</font>",
                        },
                    ],
                },
            },
        }
        return card
