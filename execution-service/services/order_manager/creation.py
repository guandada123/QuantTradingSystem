"""OrderManager 创建 mixin：下单与撤单。"""

import logging

from core.config import settings
from core.constants import SIMULATION_ACCOUNT_ID
from sqlalchemy import text

from .. import order_validator
from ..models import Order, OrderDirection, OrderType
from .contracts import _OrderManagerContract

logger = logging.getLogger("services.order_manager")


class _CreationMixin(_OrderManagerContract):
    """下单与撤单"""

    def create_order(
        self,
        ts_code: str,
        direction: str,
        order_type: str = "LIMIT",
        price: float | None = None,
        quantity: int = 100,
        strategy_name: str | None = None,
        trigger_price: float | None = None,
        source: str = "AUTO",
    ) -> Order:
        """创建订单并持久化到DB — 含输入验证"""
        # 验证输入（委托给 order_validator）
        validation_error = order_validator.validate_order_input(
            ts_code, direction, order_type, price, quantity, trigger_price
        )
        if validation_error:
            raise ValueError(validation_error)

        # 交易时间检查（模拟盘 SIM_001 免检：2026-12-21 用户「模拟盘最高授权、不做限制」）
        if not settings.ALLOW_OFF_HOURS_TRADING and self.account_id != SIMULATION_ACCOUNT_ID:
            trading_error = order_validator.check_trading_hours()
            if trading_error:
                raise ValueError(trading_error)

        order = Order(
            ts_code=ts_code,
            direction=OrderDirection(direction),
            order_type=OrderType(order_type),
            quantity=quantity,
            price=price,
            trigger_price=trigger_price,
        )
        order.strategy_name = strategy_name

        # 写入数据库
        amount = (price or 0) * quantity
        self.db.execute(
            text("""
            INSERT INTO orders (account_id, order_id, ts_code, direction, order_type, price, quantity, amount,
                               status, filled_price, filled_quantity, filled_amount,
                               commission, tax, order_source, strategy_name, trigger_price, created_at, updated_at)
            VALUES (:aid, :order_id, :ts_code, :direction, :order_type, :price, :quantity, :amount,
                    :status, 0, 0, 0, 0, 0, :order_source, :strategy_name, :trigger_price, :created_at, :updated_at)
        """),
            {
                "aid": self.account_id,
                "order_id": order.order_id,
                "ts_code": ts_code,
                "direction": direction,
                "order_type": order_type,
                "price": price,
                "quantity": quantity,
                "amount": amount,
                "status": order.status.value,
                "order_source": source,
                "strategy_name": strategy_name,
                "trigger_price": trigger_price,
                "created_at": order.created_at,
                "updated_at": order.updated_at,
            },
        )
        self.db.commit()
        logger.info(f"创建订单：{order.order_id} {direction} {ts_code} {quantity}股 @{price}")
        return order

    def cancel_order(self, order_id: str) -> bool:
        """撤销订单"""
        row = (
            self.db.execute(
                text("SELECT status FROM orders WHERE order_id = :oid AND account_id = :aid"),
                {"oid": order_id, "aid": self.account_id},
            )
            .mappings()
            .fetchone()
        )

        if not row:
            return False

        if row["status"] in ("PENDING", "SUBMITTED"):
            self.db.execute(
                text("""
                UPDATE orders SET status = 'CANCELLED', updated_at = CURRENT_TIMESTAMP
                WHERE order_id = :oid AND account_id = :aid
            """),
                {"oid": order_id, "aid": self.account_id},
            )
            self.db.commit()
            logger.info(f"撤销订单：{order_id}")
            return True
        return False
