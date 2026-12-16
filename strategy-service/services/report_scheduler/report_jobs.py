"""报告调度 — 回测日报 / 周报 / 月报任务。"""

from shared.logging_config import get_logger

from .persistence import _save_report_to_db

logger = get_logger("services.report_scheduler")


async def _job_daily_report():
    """生成日报 → 推送飞书 → 存储DB"""
    logger.info("[ReportScheduler] 开始生成回测日报...")
    try:
        from datetime import date

        from services.report_service import report_service

        report = report_service.generate_daily_report(target_date=date.today().isoformat())
        logger.info(
            f"[ReportScheduler] 日报生成完成: {report['backtest_count']} 条回测, "
            f"平均夏普 {report['summary']['avg_sharpe']}"
        )

        # 推送飞书
        try:
            from core.config import settings

            from services.feishu_alert import get_alert_service

            alert = (
                get_alert_service(settings.FEISHU_WEBHOOK)
                if hasattr(settings, "FEISHU_WEBHOOK")
                else None
            )
            if alert:
                pushed = await alert.send_backtest_report(report, "daily")
                if pushed:
                    logger.info("[ReportScheduler] 日报已推送飞书")
                else:
                    logger.warning("[ReportScheduler] 日报飞书推送未成功")
        except Exception as push_e:
            logger.warning(f"[ReportScheduler] 飞书推送失败(非致命): {push_e}")

        # 存储到数据库
        try:
            _save_report_to_db(report)
        except Exception as db_e:
            logger.warning(f"[ReportScheduler] DB存储失败(非致命): {db_e}")

    except Exception as e:
        logger.error(f"[ReportScheduler] 日报生成失败: {e}")


async def _job_weekly_report():
    """生成周报"""
    logger.info("[ReportScheduler] 开始生成回测周报...")
    try:
        from services.report_service import report_service

        report = report_service.generate_weekly_report()
        logger.info(f"[ReportScheduler] 周报生成完成: {report['backtest_count']} 条回测")

        try:
            from core.config import settings

            from services.feishu_alert import get_alert_service

            alert = (
                get_alert_service(settings.FEISHU_WEBHOOK)
                if hasattr(settings, "FEISHU_WEBHOOK")
                else None
            )
            if alert:
                pushed = await alert.send_backtest_report(report, "weekly")
                if pushed:
                    logger.info("[ReportScheduler] 周报已推送飞书")
                else:
                    logger.warning("[ReportScheduler] 周报飞书推送未成功")
        except Exception as push_e:
            logger.warning(f"[ReportScheduler] 飞书推送失败(非致命): {push_e}")

        try:
            _save_report_to_db(report)
        except Exception as db_e:
            logger.warning(f"[ReportScheduler] DB存储失败(非致命): {db_e}")

    except Exception as e:
        logger.error(f"[ReportScheduler] 周报生成失败: {e}")


async def _job_monthly_report():
    """生成月报"""
    logger.info("[ReportScheduler] 开始生成回测月报...")
    try:
        from services.report_service import report_service

        report = report_service.generate_monthly_report()
        logger.info(f"[ReportScheduler] 月报生成完成: {report['backtest_count']} 条回测")

        try:
            from core.config import settings

            from services.feishu_alert import get_alert_service

            alert = (
                get_alert_service(settings.FEISHU_WEBHOOK)
                if hasattr(settings, "FEISHU_WEBHOOK")
                else None
            )
            if alert:
                pushed = await alert.send_backtest_report(report, "monthly")
                if pushed:
                    logger.info("[ReportScheduler] 月报已推送飞书")
                else:
                    logger.warning("[ReportScheduler] 月报飞书推送未成功")
        except Exception as push_e:
            logger.warning(f"[ReportScheduler] 飞书推送失败(非致命): {push_e}")

        try:
            _save_report_to_db(report)
        except Exception as db_e:
            logger.warning(f"[ReportScheduler] DB存储失败(非致命): {db_e}")

    except Exception as e:
        logger.error(f"[ReportScheduler] 月报生成失败: {e}")
