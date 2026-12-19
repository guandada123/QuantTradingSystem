"""
任务注册 — 预设定时任务的注册与全局实例
"""

import logging

from services.scheduler.engine import TaskSchedulerService
from services.scheduler.jobs import (
    ai_review,
    daily_close_settle,
    daily_data_refresh,
    health_check,
    market_scan,
    market_snapshot,
    settle_signal_outcomes,
)

logger = logging.getLogger(__name__)


# 全局调度器实例
task_scheduler = TaskSchedulerService()


def register_default_tasks(scheduler: TaskSchedulerService):
    """注册默认预设定时任务"""

    # -------- 收盘时段任务(15:00后) --------
    # 2026-09-01 run#59：这三个作业原本没有 day_of_week，周末照常执行。
    # 实测 08-29(六)/08-30(日) 的日行情刷新各跑了约 12.5 分钟、遍历全市场
    # 约 4494 只标的 —— 周末无行情，100% 无效调用，还白耗 Tushare 配额。
    # 统一与 9:00 的智能选股扫描对齐，限定周一至周五。
    scheduler.add_cron_job(
        daily_data_refresh,
        "daily_data_refresh",
        hour=15,
        minute=10,
        name="日行情刷新",
        description="拉取当日K线、更新数据库",
        day_of_week="mon-fri",
    )
    scheduler.add_cron_job(
        daily_close_settle,
        "daily_close_settle",
        hour=15,
        minute=20,
        name="收盘归总",
        description="市值快照、收益结算",
        day_of_week="mon-fri",
    )
    scheduler.add_cron_job(
        ai_review,
        "daily_ai_review",
        hour=15,
        minute=30,
        name="AI每日复盘",
        description="AI分析当日持仓表现",
        day_of_week="mon-fri",
    )
    # 3-1b：18:15（daily_quote 就绪后）结算信号账本 T+1/T+3/T+5 胜率
    scheduler.add_cron_job(
        settle_signal_outcomes,
        "settle_signal_outcomes",
        hour=18,
        minute=15,
        name="信号胜率对账",
        description="按 daily_quote 结算 T+1/T+3/T+5 信号胜率",
        day_of_week="mon-fri",
    )

    # -------- 盘前任务(09:00前) --------
    scheduler.add_cron_job(
        market_scan,
        "market_scan",
        hour=9,
        minute=0,
        name="智能选股扫描",
        description="从股票池筛选当日标的",
        day_of_week="mon-fri",
    )

    # -------- 盘中循环(每30分钟) --------
    scheduler.add_interval_job(
        market_snapshot,
        "market_snapshot",
        minutes=30,
        name="大盘快照",
        description="记录指数行情快照",
    )

    # -------- 系统维护(每小时) --------
    scheduler.add_interval_job(
        health_check, "health_check", minutes=60, name="健康检查", description="各服务健康检查"
    )

    logger.info(f"[Scheduler] 已注册 {len(scheduler.list_jobs())} 个默认任务")
