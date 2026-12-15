"""
MiniQMT 连接器 — 下单与撤单 Mixin

从 miniqmt_connector.py 拆分；由 MiniQMTConnector 组合提供公开方法。
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .miniqmt_models import OrderDirection, OrderStatus, OrderType, PriceType

logger = logging.getLogger(__name__)


class TradingMixin:
    """委托下单/撤单能力（依赖宿主提供连接与账户状态）。"""

    account: str
    _simulate: bool
    _trader: Any
    _lock: Any

    async def ensure_connected(self) -> bool:
        """由 MiniQMTConnector 提供实现"""
        raise NotImplementedError

    async def buy(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        order_type: OrderType = OrderType.LIMIT,
    ) -> dict[str, Any]:
        """买入委托。

        Args:
            ts_code: 证券代码（格式: "000001.SZ"）
            price: 委托价格（市价单时传 0）
            quantity: 委托数量（股，必须是 100 的整数倍）
            order_type: 订单类型

        Returns:
            {"success": bool, "order_id": str, "status": str, "message": str}
        """
        return await self._place_order(
            ts_code=ts_code,
            price=price,
            quantity=quantity,
            direction=OrderDirection.BUY,
            order_type=order_type,
        )

    async def sell(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        order_type: OrderType = OrderType.LIMIT,
    ) -> dict[str, Any]:
        """卖出委托."""
        return await self._place_order(
            ts_code=ts_code,
            price=price,
            quantity=quantity,
            direction=OrderDirection.SELL,
            order_type=order_type,
        )

    async def _place_order(
        self,
        ts_code: str,
        price: float,
        quantity: int,
        direction: OrderDirection,
        order_type: OrderType,
    ) -> dict[str, Any]:
        """统一的下单入口."""
        # 参数校验
        if quantity <= 0:
            return {"success": False, "error": "quantity_must_be_positive", "quantity": quantity}
        if quantity % 100 != 0:
            return {
                "success": False,
                "error": "quantity_must_be_multiple_of_100",
                "quantity": quantity,
            }

        if not await self.ensure_connected():
            return {"success": False, "error": "not_connected"}

        # 模拟模式
        if self._simulate:
            order_id = f"SIM_{direction.value}_{ts_code}_{quantity}_{int(time.time())}"
            logger.info(
                "simulate_order order_id=%s ts_code=%s direction=%s quantity=%s price=%s",
                order_id,
                ts_code,
                direction.value,
                quantity,
                price,
            )
            return {
                "success": True,
                "order_id": order_id,
                "status": "SIMULATED",
                "message": "模拟交易模式，未实际执行",
            }

        # 真实下单
        try:
            price_type = (
                PriceType.LIMIT_PRICE if order_type == OrderType.LIMIT else PriceType.MARKET_BEST5
            )

            with self._lock:
                xt_direction = 1 if direction == OrderDirection.BUY else 2
                order_id = self._trader.order_stock(
                    account=self.account,
                    stock_code=ts_code,
                    order_type=xt_direction,
                    order_volume=quantity,
                    price_type=price_type,
                    price=price,
                    strategy_name="QTS_AUTO",
                    order_remark="QuantTradingSystem",
                )

            logger.info(
                "order_placed order_id=%s ts_code=%s direction=%s quantity=%s price=%s price_type=%s",
                order_id,
                ts_code,
                direction.value,
                quantity,
                price,
                price_type.name,
            )

            return {
                "success": True,
                "order_id": str(order_id),
                "status": OrderStatus.SUBMITTED.value,
                "message": "",
            }

        except Exception as e:
            logger.exception("order_place_error ts_code=%s direction=%s", ts_code, direction.value)
            return {"success": False, "error": str(e)}

    async def cancel_order(self, order_id: str) -> dict[str, Any]:
        """撤销委托.

        Args:
            order_id: 订单 ID

        Returns:
            {"success": bool, "message": str}
        """
        if not await self.ensure_connected():
            return {"success": False, "error": "not_connected"}

        if self._simulate:
            logger.info("simulate_cancel order_id=%s", order_id)
            return {"success": True, "message": "模拟撤单成功"}

        try:
            with self._lock:
                result = self._trader.cancel_order(
                    account=self.account,
                    order_id=int(order_id),
                )
            logger.info("order_cancelled order_id=%s result=%s", order_id, result)
            return {"success": True, "order_id": order_id, "message": "撤单已提交"}
        except Exception as e:
            logger.exception("cancel_order_error order_id=%s", order_id)
            return {"success": False, "error": str(e)}
