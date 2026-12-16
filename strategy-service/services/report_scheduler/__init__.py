"""
回测报告定时调度器 v1.0（门面）
基于 APScheduler，注册日报/周报/月报定时任务

注意：本模块存在结构化 kwargs 日志调用（如 logger.info(msg, latest_date=...)），
必须使用 shared.logging_config.get_logger —— 标准 logging.getLogger 返回的 Logger
会对额外 kwargs 抛 TypeError，并被外层 except 吞掉导致任务误报失败。DO NOT REVERT.

实现拆分至：
- registration.py：register_report_tasks
- signal_summary.py：_job_daily_signal_summary
- report_jobs.py：_job_daily_report / _job_weekly_report / _job_monthly_report
- stock_insight_jobs.py：_job_stock_insight_mainboard / _job_stock_insight_rational
- persistence.py：_save_scan_result_to_db / _normalize_report_date / _save_report_to_db
- data_quality_job.py：_job_data_quality_check

各子模块 logger 显式命名为 ``services.report_scheduler``，与拆分前日志上下文一致。
外部导入路径 ``services.report_scheduler.{register_report_tasks, _job_*, _save_*,
_normalize_report_date, get_db_session, logger}`` 保持不变。
"""

from models.database import get_db_session

from shared.logging_config import get_logger

from .data_quality_job import _job_data_quality_check
from .persistence import _normalize_report_date, _save_report_to_db, _save_scan_result_to_db
from .registration import register_report_tasks
from .report_jobs import _job_daily_report, _job_monthly_report, _job_weekly_report
from .signal_summary import _job_daily_signal_summary
from .stock_insight_jobs import _job_stock_insight_mainboard, _job_stock_insight_rational

logger = get_logger(__name__)

__all__ = [
    "_job_daily_report",
    "_job_daily_signal_summary",
    "_job_data_quality_check",
    "_job_monthly_report",
    "_job_stock_insight_mainboard",
    "_job_stock_insight_rational",
    "_job_weekly_report",
    "_normalize_report_date",
    "_save_report_to_db",
    "_save_scan_result_to_db",
    "get_db_session",
    "logger",
    "register_report_tasks",
]
