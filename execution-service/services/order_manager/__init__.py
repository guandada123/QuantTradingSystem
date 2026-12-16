"""
订单管理器 (Facade) — 订单创建、执行、状态追踪、成交记录
验证逻辑 → services/order_validator.py
查询/摘要 → services/order_admin.py
数据模型 → services/models.py
STOP条件单 → services/order_stop.py

实现拆分至：
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- base.py：_BaseMixin（__init__ 属性初始化）
- creation.py：_CreationMixin（create_order / cancel_order）
- execution.py：_ExecutionMixin（_reject_order / _execute_buy / _execute_sell / execute_order）
- queries.py：_QueriesMixin（get_order / list_orders / get_daily_summary / send_daily_summary /
  _update_order_status / _stop_processor / check_stop_orders / cancel_expired_orders）

各子模块 logger 显式命名为 ``services.order_manager``，与拆分前同一 logger 实例。
外部导入路径 ``services.order_manager.{OrderManager, Order, OrderDirection, OrderStatus,
OrderType, settings, logger}`` 保持不变。
"""

import logging

from core.config import settings

from ..models import Order, OrderDirection, OrderStatus, OrderType
from .base import _BaseMixin
from .creation import _CreationMixin
from .execution import _ExecutionMixin
from .queries import _QueriesMixin

logger = logging.getLogger(__name__)

__all__ = [
    "Order",
    "OrderDirection",
    "OrderManager",
    "OrderStatus",
    "OrderType",
    "logger",
    "settings",
]


class OrderManager(_BaseMixin, _CreationMixin, _ExecutionMixin, _QueriesMixin):
    """订单管理器"""
