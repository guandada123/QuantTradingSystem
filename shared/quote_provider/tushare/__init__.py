"""
Tushare Pro 行情数据提供者（门面）

实现拆分至：
- config.py：TUSHARE_SINGLE_REQUEST_LIMIT / FUNDAMENTAL_* 常量
- cache.py：_resolve_cn_tz / CN_TZ / _market_hour / _FUNDAMENTAL_CACHE /
  _fundamental_cache_ttl / _evict_if_full / _safe_float
- provider.py：TushareQuoteProvider

各子模块 logger 显式命名 shared.quote_provider.tushare。
外部导入路径 ``shared.quote_provider.tushare.{TushareQuoteProvider,
TUSHARE_SINGLE_REQUEST_LIMIT, FUNDAMENTAL_*, _fundamental_cache_ttl, ...}`` 保持不变。
"""

import logging

from .cache import (
    _FUNDAMENTAL_CACHE,
    CN_TZ,
    _evict_if_full,
    _fundamental_cache_ttl,
    _market_hour,
    _resolve_cn_tz,
    _safe_float,
)
from .config import (
    FUNDAMENTAL_CACHE_MAX,
    FUNDAMENTAL_CACHE_TTL_IN_REFRESH,
    FUNDAMENTAL_CACHE_TTL_SECONDS,
    FUNDAMENTAL_REFRESH_HOURS,
    FUNDAMENTAL_WINDOW_DAYS,
    TUSHARE_SINGLE_REQUEST_LIMIT,
)
from .provider import TushareQuoteProvider

logger = logging.getLogger(__name__)

__all__ = [
    "CN_TZ",
    "FUNDAMENTAL_CACHE_MAX",
    "FUNDAMENTAL_CACHE_TTL_IN_REFRESH",
    "FUNDAMENTAL_CACHE_TTL_SECONDS",
    "FUNDAMENTAL_REFRESH_HOURS",
    "FUNDAMENTAL_WINDOW_DAYS",
    "TUSHARE_SINGLE_REQUEST_LIMIT",
    "TushareQuoteProvider",
    "_FUNDAMENTAL_CACHE",
    "_evict_if_full",
    "_fundamental_cache_ttl",
    "_market_hour",
    "_resolve_cn_tz",
    "_safe_float",
    "logger",
]
