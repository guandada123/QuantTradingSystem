"""
弹性模式模块（门面）— 重试、断路器、降级。

用于保护对外部不稳定服务的调用（AkShare、大模型 API 等）。

Usage:
    from shared.resilience import retry_async, CircuitBreaker

    # 重试
    result = await retry_async(akshare_callable, "000001.SZ", max_retries=3)

    # 断路器
    breaker = CircuitBreaker("akshare", failure_threshold=5, recovery_timeout=60)
    try:
        data = await breaker.call(akshare_callable, "000001.SZ")
    except CircuitBreakerOpenError:
        data = await fallback_source.get_quote("000001.SZ")

实现拆分至：
- metrics.py：Prometheus 指标（_CB_STATE / _CB_FAILURES / _RETRY_ATTEMPTS / _HAS_PROMETHEUS）
- retry.py：retry / retry_async
- circuit_breaker.py：CircuitBreakerOpenError / CircuitBreaker / get_circuit_breaker
- safe_import.py：safe_import

外部导入路径 ``shared.resilience.{retry, retry_async, CircuitBreaker,
CircuitBreakerOpenError, get_circuit_breaker, safe_import}`` 保持不变。
"""

import logging

from .circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    _breakers,
    _breakers_lock,
    get_circuit_breaker,
)
from .metrics import _CB_FAILURES, _CB_STATE, _HAS_PROMETHEUS, _RETRY_ATTEMPTS
from .retry import retry, retry_async
from .safe_import import safe_import

logger = logging.getLogger(__name__)

__all__ = [
    "CircuitBreaker",
    "CircuitBreakerOpenError",
    "_CB_FAILURES",
    "_CB_STATE",
    "_HAS_PROMETHEUS",
    "_RETRY_ATTEMPTS",
    "_breakers",
    "_breakers_lock",
    "get_circuit_breaker",
    "logger",
    "retry",
    "retry_async",
    "safe_import",
]
