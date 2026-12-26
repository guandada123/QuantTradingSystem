"""
高级风控规则 — 飞书交互式卡片渲染

从 advanced_risk_rules.py 拆分；AdvancedRiskChecker.to_feishu_card 委托到此。
"""

from __future__ import annotations

from datetime import datetime

from .advanced_risk_models import RuleCheckResult, RuleSeverity


def build_empty_card() -> dict:
    # 2026-12-26：迁卡片 JSON 2.0
    title = "✅ 高级风控无异常"
    return {
        "schema": "2.0",
        "config": {"update_multi": True, "summary": {"content": title}},
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "template": "green",
        },
        "body": {
            "elements": [
                {
                    "tag": "markdown",
                    "content": "所有高级风控规则检查通过，未触发任何告警。",
                }
            ]
        },
    }


def build_feishu_card(results: list[RuleCheckResult], auto_execute: bool) -> dict:
    """将检查结果转换为飞书交互式卡片"""
    if not results:
        return build_empty_card()

    critical_count = sum(1 for r in results if r.severity == RuleSeverity.CRITICAL)
    warning_count = sum(1 for r in results if r.severity == RuleSeverity.WARNING)

    header_color = "red" if critical_count > 0 else ("orange" if warning_count > 0 else "blue")
    header_title = (
        f"🔴 高级风控告警 ({critical_count}严重/{warning_count}警告)"
        if critical_count > 0
        else f"🟡 高级风控提醒 ({warning_count}项)"
    )

    elements = []
    for r in results:
        icon = {"critical": "🔴", "warning": "🟡", "info": "🔵"}.get(r.severity.value, "⚪")
        elements.append(
            {
                "tag": "markdown",
                "content": f"{icon} **[{r.rule_name}]** {r.message}\n"
                f"─ 操作建议: {r.action.value} | 时间: {r.timestamp[:19]}",
            }
        )
        if r.details:
            detail_lines = "\n".join(f"  • {k}: {v}" for k, v in r.details.items() if v is not None)
            elements.append({"tag": "markdown", "content": detail_lines})

    # 2026-12-26：迁卡片 JSON 2.0；原顶层 note（非法位置）→ 末尾灰色 markdown 页脚
    elements.append(
        {
            "tag": "markdown",
            "content": (
                "<font color='grey'>试运行模式 | 自动执行: "
                f"{'ON' if auto_execute else 'OFF'} | {datetime.now().strftime('%m-%d %H:%M')}</font>"
            ),
        }
    )

    return {
        "schema": "2.0",
        "config": {"update_multi": True, "summary": {"content": header_title}},
        "header": {
            "title": {"tag": "plain_text", "content": header_title},
            "template": header_color,
        },
        "body": {"elements": elements},
    }
