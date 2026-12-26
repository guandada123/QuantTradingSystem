"""
飞书告警通知服务
支持：止损/止盈/风险事件/AI成本超标/系统异常
"""

import logging
from datetime import datetime
from enum import Enum
from typing import Any

import httpx

from shared.feishu_webhook import verify_feishu_webhook_response
from shared.middleware import trace_id_var
from shared.stock_name import fmt_stock

logger = logging.getLogger(__name__)


class AlertLevel(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertType(Enum):
    STOP_LOSS = "止损触发"
    TAKE_PROFIT = "止盈触发"
    RISK_BREACH = "风险超标"
    AI_COST = "AI成本预警"
    SYSTEM_ERROR = "系统异常"
    SIGNAL = "交易信号"


class FeishuAlertService:
    """飞书告警服务"""

    def __init__(self, webhook_url: str | None = None):
        self.webhook_url = webhook_url
        self.enabled = bool(webhook_url)

    async def send_alert(
        self,
        alert_type: AlertType,
        level: AlertLevel,
        title: str,
        content: str,
        data: dict[str, Any] | None = None,
    ) -> bool:
        """发送飞书告警"""
        if not self.enabled:
            logger.warning("飞书Webhook未配置，跳过告警")
            return False

        level_colors = {
            AlertLevel.INFO: "blue",
            AlertLevel.WARNING: "yellow",
            AlertLevel.CRITICAL: "red",
        }

        tid = trace_id_var.get()
        trace_tag = f" ｜ [trace_id: {tid[:8]}]" if tid else ""

        # 2026-12-26：告警卡迁卡片 JSON 2.0（自定义机器人 webhook 同支持 2.0；
        # note 页脚 → 灰色 markdown，body.elements + config.summary 预览）
        title_text = f"🔔 {alert_type.value}：{title}"
        elements: list[dict[str, Any]] = [
            {"tag": "markdown", "content": content},
            {"tag": "hr"},
        ]
        if data:
            data_text = "\n".join([f"- {k}: {v}" for k, v in data.items()])
            elements.append({"tag": "markdown", "content": f"**数据详情:**\n{data_text}"})
        elements.append(
            {
                "tag": "markdown",
                "content": (
                    f"<font color='grey'>🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                    f"{trace_tag} ｜ QuantTradingSystem</font>"
                ),
            }
        )

        card: dict[str, Any] = {
            "msg_type": "interactive",
            "card": {
                "schema": "2.0",
                "config": {
                    "update_multi": True,
                    "summary": {"content": title_text},
                },
                "header": {
                    "title": {"tag": "plain_text", "content": title_text},
                    "template": level_colors.get(level, "blue"),
                },
                "body": {"elements": elements},
            },
        }

        try:
            assert self.webhook_url is not None  # noqa: S101
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(self.webhook_url, json=card)
            ok, detail = verify_feishu_webhook_response(resp)
            if ok:
                logger.info(f"飞书告警发送成功: {alert_type.value}")
                return True
            logger.error(f"飞书告警发送失败: {detail}")
            return False
        except Exception as e:
            logger.error(f"飞书告警发送异常: {e}")
            return False

    async def send_stop_loss_alert(
        self, ts_code: str, entry_price: float, current_price: float, loss_ratio: float
    ):
        """止损告警"""
        label = fmt_stock(ts_code)
        await self.send_alert(
            alert_type=AlertType.STOP_LOSS,
            level=AlertLevel.CRITICAL,
            title=f"{label} 触发止损",
            content=f"**股票**: {label}\n**成本价**: ¥{entry_price:.2f}\n**当前价**: ¥{current_price:.2f}\n**亏损**: {loss_ratio:.1%}\n\n⚠ 系统将自动执行止损操作",
            data={"止损价": f"¥{entry_price * (1 - 0.08):.2f}", "建议操作": "立即卖出"},
        )

    async def send_take_profit_alert(
        self, ts_code: str, entry_price: float, current_price: float, profit_ratio: float
    ):
        """止盈告警"""
        label = fmt_stock(ts_code)
        await self.send_alert(
            alert_type=AlertType.TAKE_PROFIT,
            level=AlertLevel.INFO,
            title=f"{label} 触发止盈",
            content=f"**股票**: {label}\n**成本价**: ¥{entry_price:.2f}\n**当前价**: ¥{current_price:.2f}\n**盈利**: {profit_ratio:.1%}\n\n🎉 恭喜！已达到止盈目标",
            data={"止盈价": f"¥{entry_price * 1.30:.2f}", "建议操作": "考虑减仓或止盈"},
        )

    async def send_risk_alert(self, risk_type: str, detail: str, data: dict | None = None):
        """风险告警"""
        await self.send_alert(
            alert_type=AlertType.RISK_BREACH,
            level=AlertLevel.WARNING,
            title=risk_type,
            content=f"**风险类型**: {risk_type}\n**详情**: {detail}",
            data=data,
        )

    async def send_ai_cost_alert(self, current_cost: float, budget: float, usage_ratio: float):
        """AI成本预警"""
        level = AlertLevel.WARNING if usage_ratio > 0.8 else AlertLevel.INFO
        await self.send_alert(
            alert_type=AlertType.AI_COST,
            level=level,
            title=f"AI成本预警: 已使用{usage_ratio:.1%}",
            content=f"**已使用**: ${current_cost:.2f}\n**预算**: ${budget:.2f}\n**使用率**: {usage_ratio:.1%}\n\n{'⚠ 接近预算上限，请关注' if usage_ratio > 0.8 else '📊 预算使用正常'}",
            data={"月预算": f"${budget:.2f}", "已用": f"${current_cost:.2f}"},
        )

    async def send_signal_alert(
        self, ts_code: str, action: str, price: float, confidence: float, reason: str
    ):
        """交易信号告警"""
        emoji = "📈" if action == "BUY" else ("📉" if action == "SELL" else "⏸")
        label = fmt_stock(ts_code)
        await self.send_alert(
            alert_type=AlertType.SIGNAL,
            level=AlertLevel.INFO,
            title=f"{emoji} {action} {label}",
            content=f"**股票**: {label}\n**操作**: {action}\n**价格**: ¥{price:.2f}\n**置信度**: {confidence:.1f}%\n**理由**: {reason}",
            data={"信号": action, "置信度": f"{confidence:.1f}%"},
        )

    async def send_backtest_report(self, report: dict, report_type: str = "daily") -> bool:
        """发送回测报告到飞书；返回是否送达（业务 code/StatusCode == 0）

        Args:
            report: ReportService 生成的报告 dict，包含 feishu_card 字段
            report_type: daily / weekly / monthly
        """
        card = report.get("feishu_card")
        if not card:
            logger.warning("[FeishuAlert] 报告中无 feishu_card 字段，跳过推送")
            return False

        # 添加报告类型标签
        label_map = {"daily": "日报", "weekly": "周报", "monthly": "月报"}
        title = f"🔬 回测{label_map.get(report_type, '报告')} · {report.get('report_date', '')}"
        card["card"]["header"]["title"]["content"] = title
        # 2026-12-25：2.0 卡片用 config.summary 作会话预览，与最终标题保持一致
        summary = card["card"].get("config", {}).get("summary")
        if isinstance(summary, dict):
            summary["content"] = title

        return await self._send_card(card)

    async def _send_card(self, card: dict) -> bool:
        """发送飞书交互式卡片；返回飞书业务层是否确认成功（fail-closed）"""
        tid = trace_id_var.get()
        trace_tag = f" ｜ [trace_id: {tid[:8]}]" if tid else ""

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload = {
            "timestamp": datetime.now().strftime("%s"),
            "sign": "",  # 签名需另行配置
            **card,
        }
        footer_text = f"🕐 {timestamp}{trace_tag} ｜ QuantTradingSystem"
        inner = payload.get("card")
        if isinstance(inner, dict) and inner.get("schema") == "2.0":
            # 2026-12-25：卡片 JSON 2.0 无 note、顶层 elements → 页脚用灰色 markdown
            # 追加到 body.elements（1.0 卡片分支保持原样，向后兼容）
            body = inner.setdefault("body", {})
            body.setdefault("elements", []).append(
                {"tag": "markdown", "content": f"<font color='grey'>{footer_text}</font>"}
            )
        elif isinstance(inner, dict) and "elements" in inner:
            inner["elements"].append(
                {
                    "tag": "note",
                    "elements": [{"tag": "plain_text", "content": footer_text}],
                }
            )

        try:
            assert self.webhook_url is not None  # noqa: S101
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(self.webhook_url, json=payload)
            ok, detail = verify_feishu_webhook_response(resp)
            if ok:
                logger.info("[FeishuAlert] 卡片推送成功")
                return True
            logger.error(f"[FeishuAlert] 卡片推送失败: {detail}")
            return False
        except Exception as e:
            logger.error(f"[FeishuAlert] 卡片推送异常: {e}")
            return False


# 全局实例
alert_service = None


def get_alert_service(webhook_url: str | None = None) -> FeishuAlertService:
    """获取告警服务实例"""
    global alert_service
    if alert_service is None and webhook_url:
        alert_service = FeishuAlertService(webhook_url)
    return alert_service or FeishuAlertService()
