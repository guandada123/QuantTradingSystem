"""OrderManager 执行 mixin：订单拒绝、买卖执行与主执行流程。"""

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import text

from ..alert_utils import fire_alert
from ..order_admin import calculate_trade_cost
from ..position_manager import PositionManager
from .contracts import _OrderManagerContract

logger = logging.getLogger("services.order_manager")


class _ExecutionMixin(_OrderManagerContract):
    """订单拒绝、买卖执行与主执行流程"""

    # ─────────────────── 订单拒绝 ───────────────────
    def _reject_order(
        self,
        order_id: str,
        ts_code: str,
        direction: str,
        price: float,
        quantity: int,
        reason: str,
    ) -> dict[str, Any]:
        """统一拒绝流水线: 更新状态 + 飞书告警 + WS广播"""
        self._update_order_status(order_id, "REJECTED", error_message=reason)
        try:
            from services.feishu_alert import get_alert_service

            alert_svc = get_alert_service()
            fire_alert(
                alert_svc.send_order_rejected(
                    {
                        "ts_code": ts_code,
                        "direction": direction,
                        "quantity": quantity,
                        "price": price,
                        "order_id": order_id,
                        "account_id": self.account_id,
                    },
                    reason,
                )
            )
        except Exception as e:
            logger.warning(f"订单拒绝告警失败: {e}")
        try:
            from api.ws_execution import broadcast_order_update

            fire_alert(
                broadcast_order_update(order_id, ts_code, direction, "REJECTED", price, quantity)
            )
        except Exception as e:
            logger.warning(f"WS广播失败: {e}")
        return {"success": False, "error": reason}

    # ─────────────────── 买入执行 — 委托 PositionManager ──────────────
    def _execute_buy(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        trade_amount: float,
        commission: float,
        available_cash: float,
    ) -> None:
        """执行买入：委托 PositionManager.open_position"""
        pm = PositionManager(
            db=self.db,
            account_id=self.account_id,
            commission_rate=self.commission_rate,
            tax_rate=self.tax_rate,
        )
        result = pm.open_position(ts_code=ts_code, quantity=quantity, price=price, direction="LONG")
        if not result["success"]:
            raise ValueError(result.get("error", "开仓失败"))

    # ─────────────────── 卖出执行 — 委托 PositionManager ──────────────
    def _execute_sell(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        trade_amount: float,
        commission: float,
        tax_amount: float,
        available_cash: float,
    ) -> None:
        """执行卖出：委托 PositionManager.close_position（不创建trade记录，由execute_order统一管理）"""
        pm = PositionManager(
            db=self.db,
            account_id=self.account_id,
            commission_rate=self.commission_rate,
            tax_rate=self.tax_rate,
        )
        result = pm.close_position(
            ts_code=ts_code, quantity=quantity, price=price, record_trade=False
        )
        if not result["success"]:
            raise ValueError(result.get("error", "平仓失败"))

    # ─────────────────── 主执行流程 ───────────────────
    def execute_order(self, order_id: str) -> dict[str, Any]:
        """
        模拟执行订单（orchestrator）
        - 校验订单 & 账户 → 分发到 _execute_buy / _execute_sell
        - 记录成交 & 推送告警/WS
        """
        row = (
            self.db.execute(
                text(
                    "SELECT order_id, ts_code, direction, price, quantity, status FROM orders WHERE order_id = :oid AND account_id = :aid"
                ),
                {"oid": order_id, "aid": self.account_id},
            )
            .mappings()
            .fetchone()
        )
        if not row:
            return {"success": False, "error": "订单不存在"}
        if row["status"] not in ("PENDING", "SUBMITTED"):
            return {"success": False, "error": f"订单状态不允许执行: {row['status']}"}

        ts_code = row["ts_code"]
        direction = row["direction"]
        price = float(row["price"])
        quantity = int(row["quantity"])

        cost_info = calculate_trade_cost(
            price, quantity, direction, self.commission_rate, self.tax_rate
        )
        commission = cost_info["commission"]
        tax_amount = cost_info["tax"]
        trade_amount = price * quantity

        account = (
            self.db.execute(
                text(
                    "SELECT available_cash, total_assets, market_value FROM accounts WHERE account_id = :aid"
                ),
                {"aid": self.account_id},
            )
            .mappings()
            .fetchone()
        )
        if not account:
            return {"success": False, "error": f"账户 {self.account_id} 不存在"}

        available_cash = float(account["available_cash"])

        # 分发到方向特化方法
        try:
            if direction == "BUY":
                self._execute_buy(
                    ts_code, price, quantity, trade_amount, commission, available_cash
                )
            elif direction == "SELL":
                self._execute_sell(
                    ts_code, price, quantity, trade_amount, commission, tax_amount, available_cash
                )
        except ValueError as e:
            return self._reject_order(order_id, ts_code, direction, price, quantity, str(e))

        # 记录成交
        self.db.execute(
            text("""UPDATE orders SET status = 'FILLED', filled_price = :price, filled_quantity = :qty,
                   filled_amount = :amount, commission = :comm, tax = :tax, updated_at = CURRENT_TIMESTAMP
                   WHERE order_id = :oid AND account_id = :aid"""),
            {
                "price": price,
                "qty": quantity,
                "amount": trade_amount,
                "comm": commission,
                "tax": tax_amount,
                "oid": order_id,
                "aid": self.account_id,
            },
        )

        trade_id = f"TRD_{uuid.uuid4().hex[:12]}"
        now = datetime.now()
        self.db.execute(
            text("""INSERT INTO trades (account_id, trade_id, order_id, ts_code, direction, price, quantity, amount,
                   commission, tax, trade_date, trade_time, created_at)
                   VALUES (:aid, :tid, :oid, :tc, :dir, :price, :qty, :amount, :comm, :tax, :td, :tt, :created)"""),
            {
                "tid": trade_id,
                "oid": order_id,
                "aid": self.account_id,
                "tc": ts_code,
                "dir": direction,
                "price": price,
                "qty": quantity,
                "amount": trade_amount,
                "comm": commission,
                "tax": tax_amount,
                "td": now.date(),
                "tt": now.time(),
                "created": now,
            },
        )

        self.db.commit()
        logger.info(
            f"执行订单成功：{order_id} {direction} {ts_code} {quantity}股 @{price} 佣金={commission:.2f} 税={tax_amount:.2f}"
        )

        # 推送：飞书 + WebSocket
        try:
            from services.feishu_alert import get_alert_service

            fire_alert(
                get_alert_service().send_order_filled(
                    {
                        "order_id": order_id,
                        "ts_code": ts_code,
                        "direction": direction,
                        "price": price,
                        "quantity": quantity,
                        "amount": trade_amount,
                        "commission": commission,
                        "tax": tax_amount,
                        "account_id": self.account_id,
                    }
                )
            )
        except Exception as e:
            logger.warning(f"订单成交告警失败: {e}")

        try:
            from api.ws_execution import broadcast_order_update, broadcast_position_update

            fire_alert(
                broadcast_order_update(order_id, ts_code, direction, "FILLED", price, quantity)
            )
            fire_alert(
                broadcast_position_update(
                    ts_code, "open" if direction == "BUY" else "close", quantity, price
                )
            )
        except Exception as e:
            logger.warning(f"WebSocket 广播失败: {e}")

        return {
            "success": True,
            "order_id": order_id,
            "trade_id": trade_id,
            "direction": direction,
            "ts_code": ts_code,
            "price": price,
            "quantity": quantity,
            "amount": trade_amount,
            "commission": commission,
            "tax": tax_amount,
            "net_amount": trade_amount - commission - tax_amount
            if direction == "SELL"
            else trade_amount + commission,
        }
