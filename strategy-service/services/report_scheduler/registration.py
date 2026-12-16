"""报告调度 — 向 APScheduler 注册报告/扫描定时任务。"""

from shared.logging_config import get_logger

from .data_quality_job import _job_data_quality_check
from .report_jobs import _job_daily_report, _job_monthly_report, _job_weekly_report
from .signal_summary import _job_daily_signal_summary
from .stock_insight_jobs import (
    _job_stock_insight_mainboard,
    _job_stock_insight_rational,
)

logger = get_logger("services.report_scheduler")


def register_report_tasks(scheduler):
    """
    向现有 APScheduler 注册回测报告定时任务

    Args:
        scheduler: TaskSchedulerService 实例
    """
    # 每日信号汇总：收盘后 15:30
    scheduler.add_cron_job(
        _job_daily_signal_summary,
        "signal_daily_summary",
        hour=15,
        minute=30,
        name="每日信号汇总",
        description="汇总当日交易信号并推送飞书",
        day_of_week="mon-fri",
    )

    # 日报：每日收盘后 15:35
    scheduler.add_cron_job(
        _job_daily_report,
        "report_daily",
        hour=15,
        minute=35,
        name="回测日报",
        description="生成每日回测报告并推送飞书",
        day_of_week="mon-fri",
    )

    # 周报：每周五收盘后 15:40
    scheduler.add_cron_job(
        _job_weekly_report,
        "report_weekly",
        hour=15,
        minute=40,
        name="回测周报",
        description="生成周回测汇总报告",
        day_of_week="fri",
    )

    # 月报：每月最后一个交易日 15:45
    scheduler.add_cron_job(
        _job_monthly_report,
        "report_monthly",
        hour=15,
        minute=45,
        name="回测月报",
        description="生成月回测综合分析报告",
        day="last",  # 每月最后一天触发（APScheduler 自动处理28/29/30/31日）
    )

    # Stock Insight 定时扫描任务
    # 每个工作日 09:00 主板精选扫描
    scheduler.add_cron_job(
        _job_stock_insight_mainboard,
        "stock_insight_mainboard",
        hour=9,
        minute=0,
        name="主板精选扫描",
        description="每个工作日开盘前执行主板精选选股",
        day_of_week="mon-fri",
    )

    # 每个工作日 15:00 理性10选股扫描
    scheduler.add_cron_job(
        _job_stock_insight_rational,
        "stock_insight_rational",
        hour=15,
        minute=0,
        name="理性10选股扫描",
        description="每个工作日收盘后执行理性10选股",
        day_of_week="mon-fri",
    )

    logger.info("[ReportScheduler] 已注册 6 个报告/扫描定时任务")

    # 数据质量检查（每天 09:00 + 15:00 各一次 — v2.2 修复 Prometheus 指标空洞）
    scheduler.add_cron_job(
        _job_data_quality_check,
        "data_quality_check",
        hour=9,
        minute=15,
        name="数据质量检查",
        description="检查行情数据新鲜度/完整性/异常值",
        day_of_week="mon-fri",
    )
    scheduler.add_cron_job(
        _job_data_quality_check,
        "data_quality_check_pm",
        hour=15,
        minute=15,
        name="数据质量检查(午后)",
        description="收盘前复查数据质量",
        day_of_week="mon-fri",
    )
