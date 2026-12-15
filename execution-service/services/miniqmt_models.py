"""
MiniQMT 连接器 — 枚举与数据结构模型

从 miniqmt_connector.py 拆分，保持原公开导入路径不变。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum

# ============================================================
#  Constants
# ============================================================


class OrderType(str, Enum):
    """订单类型（映射 xtconstant）"""

    LIMIT = "LIMIT"  # 限价单
    MARKET = "MARKET"  # 市价单（最优五档即时成交剩余转限价）


class OrderDirection(str, Enum):
    """买卖方向"""

    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    """订单状态"""

    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    PARTIAL_FILL = "PARTIAL_FILL"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    ERROR = "ERROR"


class PriceType(int, Enum):
    """价格类型（映射 xtconstant）"""

    LATEST_PRICE = 5  # 最新价
    LIMIT_PRICE = 11  # 限价
    MARKET_BEST5 = 42  # 最优五档即时成交剩余转限价
    MARKET_BEST5_CANCEL = 43  # 最优五档即时成交剩余撤销


@dataclass
class Order:
    """订单数据结构"""

    order_id: str
    ts_code: str
    direction: OrderDirection
    quantity: int
    price: float
    order_type: OrderType = OrderType.LIMIT
    status: OrderStatus = OrderStatus.PENDING
    filled_qty: int = 0
    filled_avg_price: float = 0.0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    error_msg: str = ""


@dataclass
class Position:
    """持仓数据结构"""

    ts_code: str
    name: str = ""
    quantity: int = 0
    available_qty: int = 0  # 可卖数量
    avg_cost: float = 0.0
    current_price: float = 0.0
    market_value: float = 0.0
    unrealized_pnl: float = 0.0


@dataclass
class AccountInfo:
    """账户信息"""

    total_assets: float = 0.0
    available_cash: float = 0.0
    frozen_cash: float = 0.0
    market_value: float = 0.0
    total_pnl: float = 0.0
    today_pnl: float = 0.0
