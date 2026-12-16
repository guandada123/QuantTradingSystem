"""断路器：CircuitBreaker / CircuitBreakerOpenError / 全局命名断路器注册表。"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .metrics import _CB_FAILURES, _CB_STATE, _HAS_PROMETHEUS

logger = logging.getLogger("shared.resilience")


class CircuitBreakerOpenError(Exception):
    """断路器打开时抛出。"""


@dataclass
class CircuitBreaker:
    """断路器 — 连续失败达到阈值后，短时间内跳过调用。

    Usage:
        breaker = CircuitBreaker("akshare", failure_threshold=5, recovery_timeout=60)

        async def get_quote(ts_code: str):
            try:
                return await breaker.call(akshare_get_quote, ts_code)
            except CircuitBreakerOpenError:
                return await tencent_get_quote(ts_code)  # 降级
    """

    name: str
    failure_threshold: int = 5
    recovery_timeout: float = 60.0  # 断路器打开后等待多少秒再尝试恢复

    _failures: int = field(default=0, init=False)
    _last_failure_time: float = field(default=0.0, init=False)
    _state: str = field(default="CLOSED", init=False)  # CLOSED | OPEN | HALF_OPEN
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    @property
    def is_open(self) -> bool:
        """断路器是否打开（拒绝请求）"""
        with self._lock:
            if self._state == "CLOSED":
                return False
            if self._state == "OPEN":
                # 检查是否可以恢复
                if time.time() - self._last_failure_time > self.recovery_timeout:
                    self._state = "HALF_OPEN"
                    logger.info(
                        "circuit_breaker_half_open name=%s elapsed=%.1f",
                        self.name,
                        time.time() - self._last_failure_time,
                    )
                    return False
                return True
            # HALF_OPEN — 允许通过
            return False

    def record_success(self) -> None:
        """记录成功——关闭断路器"""
        with self._lock:
            self._failures = 0
            if self._state != "CLOSED":
                logger.info("circuit_breaker_closed name=%s", self.name)
                self._state = "CLOSED"
        self._update_prometheus()

    def record_failure(self) -> None:
        """记录失败——可能触发断路器打开"""
        with self._lock:
            self._failures += 1
            self._last_failure_time = time.time()

            if self._failures >= self.failure_threshold:
                if self._state != "OPEN":
                    self._state = "OPEN"
                    logger.error(
                        "circuit_breaker_opened name=%s failures=%s threshold=%s",
                        self.name,
                        self._failures,
                        self.failure_threshold,
                    )
        self._update_prometheus()
        if _HAS_PROMETHEUS:
            _CB_FAILURES.labels(name=self.name).inc()

    async def call(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        """通过断路器调用函数。

        Raises:
            CircuitBreakerOpenError: 断路器打开
            原始异常: 调用失败（HALF_OPEN 状态下失败会重新打开断路器）
        """
        if self.is_open:
            raise CircuitBreakerOpenError(
                f"Circuit breaker '{self.name}' is OPEN "
                f"(failures={self._failures}/{self.failure_threshold})"
            )

        try:
            result = (
                await func(*args, **kwargs)
                if asyncio.iscoroutinefunction(func)
                else func(*args, **kwargs)
            )
            self.record_success()
            return result
        except Exception:
            self.record_failure()
            raise

    def _update_prometheus(self) -> None:
        """更新 Prometheus 指标."""
        if not _HAS_PROMETHEUS:
            return
        state_map = {"CLOSED": 0, "OPEN": 1, "HALF_OPEN": 2}
        _CB_STATE.labels(name=self.name).set(state_map.get(self._state, -1))


# ============================================================
#  Global Circuit Breakers
# ============================================================

# 全局断路器实例——按服务名索引
_breakers: dict[str, CircuitBreaker] = {}
_breakers_lock = threading.Lock()


def get_circuit_breaker(
    name: str,
    failure_threshold: int = 5,
    recovery_timeout: float = 60.0,
) -> CircuitBreaker:
    """获取或创建命名断路器。

    断路器是全局单例，按 name 去重。
    """
    with _breakers_lock:
        if name not in _breakers:
            _breakers[name] = CircuitBreaker(
                name=name,
                failure_threshold=failure_threshold,
                recovery_timeout=recovery_timeout,
            )
            logger.info("circuit_breaker_created name=%s", name)
        return _breakers[name]
