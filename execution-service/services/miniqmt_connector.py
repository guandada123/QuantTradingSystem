"""
MiniQMT 连接器 v2 — 基于 xtquant SDK 的真实交易对接。

模块结构（2026-12 拆分，公共导入路径保持不变）：
  - miniqmt_models.py         枚举与数据结构（Order/Position/AccountInfo）
  - miniqmt_callback.py       xtquant 交易回调处理器
  - miniqmt_trading_mixin.py  下单/撤单能力
  - miniqmt_query_mixin.py    持仓/账户/订单查询与健康检查

Features:
- 真实的 xtquant 集成（xtdata + xttrader）
- 连接生命周期管理（自动重连、心跳检测）
- 限价/市价下单 + 撤单
- 持仓查询、账户查询、订单查询
- 回调驱动的订单状态追踪
- 模拟模式优雅降级（无 QMT 客户端时自动切换）
- 线程安全（threading.Lock）
- 结构化日志 + 链路追踪

Requirements:
    pip install xtquant  # 需同花顺 QMT 客户端已安装

Usage:
    async with MiniQMTConnector(user="xxx", path="C:\\国金QMT交易端") as conn:
        result = await conn.buy("000001.SZ", price=12.50, quantity=100)
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Any

from .miniqmt_callback import _TradingCallback
from .miniqmt_models import (
    AccountInfo,
    Order,
    OrderDirection,
    OrderStatus,
    OrderType,
    Position,
    PriceType,
)
from .miniqmt_query_mixin import QueryMixin
from .miniqmt_trading_mixin import TradingMixin

logger = logging.getLogger(__name__)

__all__ = [
    "AccountInfo",
    "MiniQMTConnector",
    "Order",
    "OrderDirection",
    "OrderStatus",
    "OrderType",
    "Position",
    "PriceType",
    "create_connector",
]


# ============================================================
#  MiniQMT Connector
# ============================================================


class MiniQMTConnector(TradingMixin, QueryMixin):
    """MiniQMT 交易连接器 — 封装 xtquant SDK。

    Args:
        user: MiniQMT 用户名（资金账号）
        path: QMT 客户端安装路径（默认从环境变量 QMT_PATH 读取）
        account: 交易账号（默认同 user）
        session_id: 会话 ID（默认自动生成）
        simulate: 强制模拟模式（跳过 xtquant 导入）
    """

    _SIMULATE_FLAG = True  # 默认模拟模式，需显式关闭

    def __init__(
        self,
        user: str | None = None,
        password: str | None = None,
        path: str | None = None,
        account: str | None = None,
        session_id: int | None = None,
        simulate: bool | None = None,
    ) -> None:
        self.user = user or os.environ.get("MINIQMT_USER", "")
        self.password = password or os.environ.get("MINIQMT_PASSWORD", "")
        self.path = path or os.environ.get("QMT_PATH", "")
        self.account = account or self.user
        self.session_id = session_id or int(time.time() * 1000) % 1000000

        # 模式判断：显式传入 > 类标志 > 是否可导入 xtquant
        self._simulate = simulate if simulate is not None else self._SIMULATE_FLAG
        if not self._simulate:
            self._simulate = not self._can_import_xtquant()

        self._trader: Any = None
        self._callback = _TradingCallback()
        self._lock = threading.Lock()
        self._connected = False

        if self._simulate:
            logger.info("mini_qmt_mode=simulate")
        else:
            logger.info("mini_qmt_mode=live user=%s account=%s", self.user, self.account)

    # ---- Lifecycle ----

    @staticmethod
    def _can_import_xtquant() -> bool:
        """检测 xtquant 是否可用."""
        try:
            import xtquant

            return True
        except ImportError:
            logger.warning("xtquant_not_installed — falling back to simulate mode")
            return False

    async def connect(self) -> bool:
        """连接 MiniQMT 交易服务器。

        Returns:
            True 表示连接成功（或模拟模式启动成功）。
        """
        if self._simulate:
            logger.info("mini_qmt_simulate_connected")
            self._connected = True
            return True

        try:
            from xtquant import xttrader

            with self._lock:
                self._trader = xttrader.XtQuantTrader(
                    path=self.path,
                    session_id=self.session_id,
                )
                self._trader.register_callback(self._callback)
                self._trader.start()

            # 等待连接确认（最多 10 秒）
            connected = self._callback.wait_connected(timeout=10)
            if not connected:
                logger.error("mini_qmt_connect_timeout")
                return False

            # 订阅账号
            subscribe_result = self._trader.subscribe(self.account)
            if subscribe_result != 0:
                logger.error(
                    "mini_qmt_subscribe_failed account=%s code=%s", self.account, subscribe_result
                )
                return False

            self._connected = True
            logger.info("mini_qmt_live_connected account=%s", self.account)
            return True

        except Exception as e:
            logger.exception("mini_qmt_connect_error")
            self._connected = False
            return False

    async def disconnect(self) -> None:
        """断开连接."""
        self._connected = False
        if self._trader and not self._simulate:
            with self._lock:
                try:
                    self._trader.stop()
                except Exception as e:
                    logger.warning("mini_qmt_disconnect_error error=%s", str(e))
        logger.info("mini_qmt_disconnected")

    @property
    def connected(self) -> bool:
        return self._connected

    async def ensure_connected(self) -> bool:
        """确保连接有效，若断开则重连."""
        if self._connected:
            return True
        return await self.connect()

    # ---- Context Manager ----

    async def __aenter__(self) -> MiniQMTConnector:
        await self.connect()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.disconnect()


# ============================================================
#  Factory
# ============================================================


@asynccontextmanager
async def create_connector(
    simulate: bool = True,
    user: str | None = None,
    password: str | None = None,
    path: str | None = None,
):
    """创建 MiniQMT 连接器的便捷工厂（async context manager）。

    Usage:
        async with create_connector(simulate=False) as conn:
            result = await conn.buy("000001.SZ", 12.50, 100)
    """
    connector = MiniQMTConnector(
        user=user,
        password=password,
        path=path,
        simulate=simulate,
    )
    try:
        await connector.connect()
        yield connector
    finally:
        await connector.disconnect()
