"""RiskController 监控 mixin：持仓监控、告警发送与自动平仓。"""

import logging
from typing import Any

from core.config import settings
from sqlalchemy import text

from ..alert_utils import fire_alert
from ..circuit_breaker import circuit_breaker
from .contracts import _RiskControllerContract

logger = logging.getLogger("services.risk_controller")


class _MonitorMixin(_RiskControllerContract):
    """持仓监控、告警发送与自动平仓"""

    def monitor_positions(self, *, preview: bool = False) -> dict[str, Any]:
        """只检查本账户。预览模式在进入任何记录、通知和执行逻辑之前返回。"""
        alerts: list[dict[str, Any]] = []
        executed = []

        if not self.db:
            return {"alerts": [], "executed": [], "total_alerts": 0, "total_executed": 0}

        positions = (
            self.db.execute(
                text(
                    "SELECT ts_code, cost_price, current_price, total_quantity, available_quantity "
                    "FROM positions WHERE total_quantity > 0 AND account_id = :aid"
                ),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchall()
        )

        if preview:
            for pos in positions:
                cost = float(pos["cost_price"])
                price = float(pos["current_price"]) if pos["current_price"] else cost
                for check in (self.check_stop_loss, self.check_take_profit):
                    signal = check(pos["ts_code"], cost, price)
                    if signal["triggered"]:
                        alerts.append(signal)
            return {
                "alerts": alerts,
                "executed": [],
                "total_alerts": len(alerts),
                "total_executed": 0,
            }

        for pos in positions:
            ts_code = pos["ts_code"]
            cost_price = float(pos["cost_price"])
            current_price = float(pos["current_price"]) if pos["current_price"] else cost_price
            total_quantity = int(pos["total_quantity"])
            available_quantity = int(pos.get("available_quantity", total_quantity))

            # 止损检查
            sl_result = self.check_stop_loss(ts_code, cost_price, current_price)
            if sl_result["triggered"]:
                alerts.append(sl_result)
                self.log_risk_event(
                    event_type="STOP_LOSS",
                    severity="HIGH",
                    ts_code=ts_code,
                    description=sl_result["message"],
                    threshold_value=self.stop_loss_ratio,
                    actual_value=sl_result["loss_ratio"],
                )
                self._send_signal_alerts(
                    "STOP_LOSS",
                    ts_code,
                    cost_price,
                    current_price,
                    total_quantity,
                    sl_result["message"],
                )
                # 自动执行平仓
                if settings.AUTO_EXECUTE_STOP_LOSS and available_quantity > 0:
                    close_result = self._auto_close_position(
                        ts_code, available_quantity, current_price, "止损"
                    )
                    if close_result is not None:
                        executed.append(
                            {
                                "ts_code": ts_code,
                                "action": "STOP_LOSS_EXECUTED",
                                "quantity": available_quantity,
                                "price": current_price,
                                "pnl": close_result.get("profit_loss", 0),
                            }
                        )
                        circuit_breaker.record_loss()
                        self.log_risk_event(
                            event_type="STOP_LOSS_EXECUTED",
                            severity="HIGH",
                            ts_code=ts_code,
                            description=f"止损自动平仓: {available_quantity}股 @{current_price}",
                            action_taken="AUTO_CLOSE",
                        )
                        logger.info(
                            f"止损自动平仓: {ts_code} {available_quantity}股 @{current_price}"
                        )

            # 止盈检查
            tp_result = self.check_take_profit(ts_code, cost_price, current_price)
            if tp_result["triggered"]:
                alerts.append(tp_result)
                self.log_risk_event(
                    event_type="TAKE_PROFIT",
                    severity="MEDIUM",
                    ts_code=ts_code,
                    description=tp_result["message"],
                    threshold_value=self.take_profit_ratio,
                    actual_value=tp_result["profit_ratio"],
                )
                self._send_signal_alerts(
                    "TAKE_PROFIT",
                    ts_code,
                    cost_price,
                    current_price,
                    total_quantity,
                    tp_result["message"],
                )
                # 自动执行平仓
                if settings.AUTO_EXECUTE_TAKE_PROFIT and available_quantity > 0:
                    close_result = self._auto_close_position(
                        ts_code, available_quantity, current_price, "止盈"
                    )
                    if close_result is not None:
                        executed.append(
                            {
                                "ts_code": ts_code,
                                "action": "TAKE_PROFIT_EXECUTED",
                                "quantity": available_quantity,
                                "price": current_price,
                                "pnl": close_result.get("profit_loss", 0),
                            }
                        )
                        circuit_breaker.record_profit()
                        self.log_risk_event(
                            event_type="TAKE_PROFIT_EXECUTED",
                            severity="MEDIUM",
                            ts_code=ts_code,
                            description=f"止盈自动平仓: {available_quantity}股 @{current_price}",
                            action_taken="AUTO_CLOSE",
                        )
                        logger.info(
                            f"止盈自动平仓: {ts_code} {available_quantity}股 @{current_price}"
                        )

        return {
            "alerts": alerts,
            "executed": executed,
            "total_alerts": len(alerts),
            "total_executed": len(executed),
        }

    def _send_signal_alerts(
        self,
        signal_type: str,
        ts_code: str,
        cost_price: float,
        current_price: float,
        total_quantity: int,
        message: str,
    ) -> None:
        """发送止损/止盈飞书告警；止损额外发送风控触发告警，异常只记 debug。"""
        label = "止损" if signal_type == "STOP_LOSS" else "止盈"
        try:
            from services.feishu_alert import get_alert_service

            alert_svc = get_alert_service()
            if signal_type == "STOP_LOSS":
                fire_alert(alert_svc.send_risk_triggered(ts_code, f"{label}触发", message))
            fire_alert(
                alert_svc.send_position_alert(
                    {
                        "ts_code": ts_code,
                        "cost_price": cost_price,
                        "current_price": current_price,
                        "quantity": total_quantity,
                    },
                    f"{label}触发",
                )
            )
        except Exception as e:
            logger.debug(f"{label}告警发送失败: {e}")

    def _auto_close_position(
        self, ts_code: str, quantity: int, price: float, label: str
    ) -> dict[str, Any] | None:
        """自动平仓；成功返回平仓结果，失败或异常返回 None。"""
        if self.db is None:
            return None
        try:
            from services.position_manager import PositionManager

            pm = PositionManager(
                db=self.db,
                account_id=self.account_id,
                commission_rate=0.0003,
                min_commission=5.0,
                tax_rate=0.001,
            )
            close_result = pm.close_position(ts_code=ts_code, quantity=quantity, price=price)
            if close_result["success"]:
                return close_result
            logger.error(f"{label}平仓失败: {ts_code} - {close_result.get('error')}")
        except Exception as e:
            logger.error(f"{label}平仓异常: {ts_code} - {e}")
        return None
