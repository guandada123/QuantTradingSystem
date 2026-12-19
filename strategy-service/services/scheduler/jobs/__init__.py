"""
任务实现 — 6 个预设定时任务的具体业务逻辑（门面）

结构化日志字段说明：
    - duration_ms: 任务执行耗时（毫秒）
    - count: 处理的数据量
    - tokens_in/tokens_out/cost: AI API 调用统计
    - fallback: 降级链标记

实现拆分至：
- data_jobs.py：daily_data_refresh / daily_close_settle
- ai_jobs.py：ai_review
- market_jobs.py：market_scan / market_snapshot
- health_jobs.py：health_check

各子模块 logger 显式命名为 ``services.scheduler.jobs``，与拆分前日志上下文一致。
外部导入路径 ``services.scheduler.jobs.{daily_data_refresh, daily_close_settle, ai_review,
market_scan, market_snapshot, health_check, logger}`` 保持不变。
"""

from shared.structured_log import get_logger

from .ai_jobs import ai_review
from .data_jobs import daily_close_settle, daily_data_refresh
from .health_jobs import health_check
from .market_jobs import market_scan, market_snapshot
from .signal_jobs import settle_signal_outcomes

logger = get_logger(__name__)

__all__ = [
    "ai_review",
    "daily_close_settle",
    "daily_data_refresh",
    "health_check",
    "logger",
    "market_scan",
    "market_snapshot",
    "settle_signal_outcomes",
]
