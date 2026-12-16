"""
数据获取服务 v4.0（门面）
通过 QuoteProviderFactory 支持多数据源动态切换。
主数据源由配置 QTS_DATA_SOURCE 控制（tushare / tdx / akshare）

实现拆分至：
- state.py：熔断常量与模块级 _METHOD_COOLDOWN / _METHOD_FAILURES（跨实例共享）
- helpers.py：_close_is_usable
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- base.py：_BaseMixin（__init__ / pro / set_data_source / _get_name / _empty_quote）
- quotes.py：_QuotesMixin（行情代理、通用降级链与熔断、指数/日线/基本面）
- market.py：_MarketMixin（股票池、日线同步、选股扫描与复盘）

外部导入路径 ``services.data_service.{DataService, FALLBACK_SOURCES, fetch_fundamental,
_METHOD_COOLDOWN, _METHOD_FAILURES, ...}`` 保持不变。
"""

from services.data_models import FALLBACK_SOURCES
from shared.quote_provider.tencent_quote import fetch_fundamental
from shared.structured_log import get_logger

from .base import _BaseMixin
from .helpers import _close_is_usable
from .market import _MarketMixin
from .quotes import _QuotesMixin
from .state import (
    _METHOD_COOLDOWN,
    _METHOD_FAILURES,
    COOLDOWN_MAX_SECONDS,
    PROGRAMMING_ERRORS,
    SOURCE_COOLDOWN_SECONDS,
    SYSTEMIC_FAILURE_THRESHOLD,
)

logger = get_logger(__name__)

__all__ = [
    "COOLDOWN_MAX_SECONDS",
    "DataService",
    "FALLBACK_SOURCES",
    "PROGRAMMING_ERRORS",
    "SOURCE_COOLDOWN_SECONDS",
    "SYSTEMIC_FAILURE_THRESHOLD",
    "_METHOD_COOLDOWN",
    "_METHOD_FAILURES",
    "_close_is_usable",
    "fetch_fundamental",
    "logger",
]


class DataService(_BaseMixin, _QuotesMixin, _MarketMixin):
    """
    数据获取服务（兼容原有接口）

    内部使用 QuoteProviderFactory 提供多数据源支持。
    可通过 set_data_source() 动态切换数据源（如 tdx → tushare → akshare）。
    """
