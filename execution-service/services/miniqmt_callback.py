"""
MiniQMT 连接器 — xtquant 交易回调处理器

从 miniqmt_connector.py 拆分。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from .miniqmt_models import Order, OrderDirection, OrderStatus, OrderType, PriceType

logger = logging.getLogger(__name__)


# ============================================================
#  Callback Handler
# ============================================================


class _TradingCallback:
    """xtquant 交易回调处理器（非阻塞）。"""

    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}
        self._lock = threading.Lock()
        self._connected = threading.Event()

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def wait_connected(self, timeout: float | None = None) -> bool:
        """等待连接成功，返回是否在超时前连接"""
        return self._connected.wait(timeout=timeout)

    # ---- xtquant 回调接口 ----

    def on_disconnected(self) -> None:
        logger.warning("mini_qmt_disconnected")
        self._connected.clear()

    def on_connected(self) -> None:
        logger.info("mini_qmt_connected")
        self._connected.set()

    def on_stock_order(
        self,
        order: Any,  # xtquant.XtOrder
    ) -> None:
        """订单状态变更回调."""
        with self._lock:
            self._orders[order.order_id] = Order(
                order_id=str(order.order_id),
                ts_code=order.stock_code,
                direction=OrderDirection.BUY if order.direction == 1 else OrderDirection.SELL,
                quantity=order.order_volume,
                price=order.price,
                order_type=OrderType.LIMIT
                if order.price_type == PriceType.LIMIT_PRICE
                else OrderType.MARKET,
                status=self._map_order_status(order.order_status),
                filled_qty=order.traded_volume,
                filled_avg_price=order.traded_price if order.traded_volume > 0 else 0.0,
                error_msg=order.order_remark or "",
            )
        logger.info(
            "order_update order_id=%s status=%s filled_qty=%s",
            order.order_id,
            self._map_order_status(order.order_status).value,
            order.traded_volume,
        )

    def on_stock_asset(self, asset: Any) -> None:
        """账户资产变更回调."""
        logger.info("account_update available=%s", asset.cash)

    def on_stock_position(self, position: Any) -> None:
        """持仓变更回调."""
        logger.info(
            "position_update ts_code=%s qty=%s pnl=%s",
            position.stock_code,
            position.volume,
            position.profit,
        )

    # ---- Helpers ----

    @staticmethod
    def _map_order_status(xt_status: int) -> OrderStatus:
        """映射 xtquant 订单状态到内部枚举."""
        # xtquant order_status values:
        # 48: 未报, 49: 待报, 50: 已报, 51: 已报待撤,
        # 52: 部成待撤, 53: 部撤, 54: 已撤, 55: 部成,
        # 56: 已成, 57: 废单
        status_map = {
            48: OrderStatus.PENDING,
            49: OrderStatus.PENDING,
            50: OrderStatus.SUBMITTED,
            51: OrderStatus.SUBMITTED,
            52: OrderStatus.PARTIAL_FILL,
            53: OrderStatus.PARTIAL_FILL,
            54: OrderStatus.CANCELLED,
            55: OrderStatus.PARTIAL_FILL,
            56: OrderStatus.FILLED,
            57: OrderStatus.REJECTED,
        }
        return status_map.get(xt_status, OrderStatus.PENDING)

    def get_order(self, order_id: str) -> Order | None:
        with self._lock:
            return self._orders.get(order_id)
