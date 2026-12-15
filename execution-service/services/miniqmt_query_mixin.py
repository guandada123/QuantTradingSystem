"""
MiniQMT 连接器 — 持仓/账户/订单查询与健康检查 Mixin

从 miniqmt_connector.py 拆分；由 MiniQMTConnector 组合提供公开方法。
"""

from __future__ import annotations

import logging
from typing import Any

from .miniqmt_callback import _TradingCallback
from .miniqmt_models import AccountInfo, Order, Position

logger = logging.getLogger(__name__)


class QueryMixin:
    """查询与健康检查能力（依赖宿主提供连接、锁与回调缓存）。"""

    account: str
    path: str
    _simulate: bool
    _connected: bool
    _trader: Any
    _lock: Any
    _callback: _TradingCallback

    @staticmethod
    def _can_import_xtquant() -> bool:
        """由 MiniQMTConnector 提供实现"""
        raise NotImplementedError

    async def get_positions(self) -> list[Position]:
        """查询当前持仓."""
        if self._simulate or not self._connected:
            return []

        try:
            from xtquant import xtdata

            with self._lock:
                positions = self._trader.query_stock_position(self.account)

            result: list[Position] = []
            for pos in positions or []:
                # 获取实时行情
                snapshot = xtdata.get_full_tick([pos.stock_code])
                current_price = snapshot[pos.stock_code].lastPrice if snapshot else 0.0

                result.append(
                    Position(
                        ts_code=pos.stock_code,
                        quantity=pos.volume,
                        available_qty=pos.can_use_volume,
                        avg_cost=pos.avg_price,
                        current_price=current_price,
                        market_value=pos.market_value,
                        unrealized_pnl=pos.profit,
                    )
                )

            logger.info("positions_queried count=%s", len(result))
            return result

        except Exception:
            logger.exception("get_positions_error")
            return []

    async def get_account_info(self) -> AccountInfo:
        """查询账户信息."""
        if self._simulate or not self._connected:
            return AccountInfo()

        try:
            with self._lock:
                asset = self._trader.query_stock_asset(self.account)

            return AccountInfo(
                total_assets=asset.total_asset if asset else 0.0,
                available_cash=asset.cash if asset else 0.0,
                frozen_cash=asset.frozen_cash if asset else 0.0,
                market_value=asset.market_value if asset else 0.0,
                total_pnl=asset.total_profit if asset else 0.0,
                today_pnl=getattr(asset, "position_profit", 0.0) or 0.0,
            )
        except Exception:
            logger.exception("get_account_info_error")
            return AccountInfo()

    async def get_order(self, order_id: str) -> Order | None:
        """查询订单详情（从回调缓存读取）."""
        return self._callback.get_order(order_id)

    async def get_orders(self) -> list[dict[str, Any]]:
        """查询当日所有委托."""
        if self._simulate or not self._connected:
            return []

        try:
            with self._lock:
                orders = self._trader.query_stock_orders(self.account)

            return [
                {
                    "order_id": str(o.order_id),
                    "ts_code": o.stock_code,
                    "direction": "BUY" if o.direction == 1 else "SELL",
                    "quantity": o.order_volume,
                    "price": o.price,
                    "status": self._callback._map_order_status(o.order_status).value,
                    "filled_qty": o.traded_volume,
                }
                for o in (orders or [])
            ]
        except Exception:
            logger.exception("get_orders_error")
            return []

    # ---- Health Check ----

    async def health_check(self) -> dict[str, Any]:
        """连接健康检查."""
        if self._simulate:
            return {"status": "simulate", "connected": True}

        return {
            "status": "live" if self._connected else "disconnected",
            "connected": self._connected,
            "account": self.account,
            "xtquant_available": self._can_import_xtquant(),
            "qmt_path": self.path,
        }
