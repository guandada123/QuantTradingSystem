"""
风险控制器（门面）
交易风险检查、止损止盈监控、仓位限制、熔断机制、DB持久化

熔断状态机已拆至 services.circuit_breaker，本模块重新导出以保持导入路径兼容。

实现拆分至：
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- base.py：_BaseMixin（__init__ 属性初始化）
- checks.py：_ChecksMixin（pre_trade_check / check_trade_risk / check_stop_loss / check_take_profit）
- monitor.py：_MonitorMixin（monitor_positions / _send_signal_alerts / _auto_close_position）
- events.py：_EventsMixin（log_risk_event / get_risk_events / _build_result）

各子模块 logger 显式命名为 ``services.risk_controller``，与拆分前 logger 实例一致。
外部导入路径 ``services.risk_controller.{RiskController, CircuitBreaker, circuit_breaker,
logger}`` 保持不变。
"""

import logging

from core.config import settings

from ..circuit_breaker import CircuitBreaker, circuit_breaker
from .base import _BaseMixin
from .checks import _ChecksMixin
from .events import _EventsMixin
from .monitor import _MonitorMixin

logger = logging.getLogger(__name__)

__all__ = ["CircuitBreaker", "RiskController", "circuit_breaker", "logger", "settings"]


class RiskController(_BaseMixin, _ChecksMixin, _MonitorMixin, _EventsMixin):
    """交易风险控制器"""
