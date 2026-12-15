"""
交易熔断器 — 连续止损后自动暂停交易

从 risk_controller.py 拆出，独立承担熔断状态机职责；
``services.risk_controller`` 仍 re-export ``CircuitBreaker`` 与全局 ``circuit_breaker``，
外部导入路径保持兼容。
"""

import logging
from datetime import datetime
from typing import Any

from core.config import settings

logger = logging.getLogger(__name__)


class CircuitBreaker:
    """交易熔断器 — 连续止损后自动暂停交易"""

    def __init__(self, max_consecutive_losses: int = 3, cooldown_minutes: int = 30):
        self.max_consecutive_losses = max_consecutive_losses
        self.cooldown_minutes = cooldown_minutes
        self._consecutive_losses = 0
        self._is_open = False
        self._opened_at: datetime | None = None

    def record_loss(self):
        """记录一次止损事件"""
        self._consecutive_losses += 1
        if self._consecutive_losses >= self.max_consecutive_losses:
            self._is_open = True
            self._opened_at = datetime.now()
            logger.warning(
                f"熔断触发！连续{self._consecutive_losses}次止损，暂停交易{self.cooldown_minutes}分钟"
            )

    def record_profit(self):
        """记录盈利，重置计数"""
        self._consecutive_losses = 0

    def is_allowed(self) -> bool:
        """检查是否允许交易"""
        if not self._is_open:
            return True
        if self._opened_at is None:
            return True
        elapsed = (datetime.now() - self._opened_at).total_seconds() / 60
        if elapsed >= self.cooldown_minutes:
            # 冷却到期，自动恢复
            self._is_open = False
            self._consecutive_losses = 0
            self._opened_at = None
            logger.info("熔断冷却结束，恢复交易")
            return True
        return False

    def reset(self):
        """手动重置熔断器"""
        self._consecutive_losses = 0
        self._is_open = False
        self._opened_at = None
        logger.info("熔断器已手动重置")

    @property
    def status(self) -> dict[str, Any]:
        return {
            "is_open": self._is_open,
            "consecutive_losses": self._consecutive_losses,
            "opened_at": self._opened_at.isoformat() if self._opened_at else None,
            "cooldown_remaining_minutes": max(
                0,
                round(
                    (
                        self.cooldown_minutes
                        - (datetime.now() - self._opened_at).total_seconds() / 60
                    ),
                    1,
                ),
            )
            if self._opened_at and self._is_open
            else 0,
        }


# 全局熔断器实例
circuit_breaker = CircuitBreaker(
    max_consecutive_losses=settings.CB_CONSECUTIVE_LOSSES,
    cooldown_minutes=settings.CB_COOLDOWN_MINUTES,
)
