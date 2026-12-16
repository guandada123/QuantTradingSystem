"""报告调度 — Stock Insight 定时扫描任务（主板精选 / 理性10选股）。"""

from shared.logging_config import get_logger

from .persistence import _save_scan_result_to_db

logger = get_logger("services.report_scheduler")


async def _job_stock_insight_mainboard():
    """主板精选定时扫描：每个工作日 09:00 执行"""
    logger.info("[ReportScheduler] 开始主板精选定时扫描...")
    try:
        from core.config import settings

        from services.data_service import DataService
        from services.stock_insight_engine import StockInsightEngine

        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
        engine = StockInsightEngine(ds)

        # 执行主板精选扫描
        results = engine.scan_mainboard(top_n=10)
        count = len(results) if results else 0

        logger.info(f"[ReportScheduler] 主板精选扫描完成，选中 {count} 只股票")

        # 推送飞书通知
        if count > 0:
            try:
                from services.feishu_alert import AlertLevel, AlertType, get_alert_service

                alert = get_alert_service(settings.FEISHU_WEBHOOK)
                if alert and alert.enabled:
                    content = f"**主板精选扫描完成**\n\n共选中 {count} 只股票：\n\n"
                    for i, stock in enumerate(results[:5]):
                        content += f"{i + 1}. {stock.get('code', 'N/A')} {stock.get('name', 'N/A')} - 综合得分: {stock.get('final_score', 0):.1f}\n"
                    if count > 5:
                        content += f"\n... 还有 {count - 5} 只股票\n"

                    await alert.send_alert(
                        alert_type=AlertType.SIGNAL,
                        level=AlertLevel.INFO,
                        title="主板精选扫描结果",
                        content=content,
                        data={"选中数量": str(count)},
                    )
            except Exception as push_e:
                logger.warning(f"[ReportScheduler] 主板精选飞书推送失败(非致命): {push_e}")

        # 保存结果到数据库（可选）
        try:
            _save_scan_result_to_db("mainboard", results)
        except Exception as db_e:
            logger.warning(f"[ReportScheduler] 扫描结果DB存储失败(非致命): {db_e}")

    except Exception as e:
        logger.error(f"[ReportScheduler] 主板精选扫描失败: {e}")


async def _job_stock_insight_rational():
    """理性10选股定时扫描：每个工作日 15:00 执行"""
    logger.info("[ReportScheduler] 开始理性10选股定时扫描...")
    try:
        from core.config import settings

        from services.data_service import DataService
        from services.stock_insight_engine import StockInsightEngine

        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
        engine = StockInsightEngine(ds)

        # 执行理性10选股扫描
        results = engine.scan_rational(top_n=10)
        count = len(results) if results else 0

        logger.info(f"[ReportScheduler] 理性10选股扫描完成，选中 {count} 只股票")

        # 分类统计
        long_term_count = (
            len([r for r in results if r.get("selection_type") == "long_term"]) if results else 0
        )
        short_term_count = (
            len([r for r in results if r.get("selection_type") == "short_term"]) if results else 0
        )

        # 推送飞书通知
        if count > 0:
            try:
                from services.feishu_alert import AlertLevel, AlertType, get_alert_service

                alert = get_alert_service(settings.FEISHU_WEBHOOK)
                if alert and alert.enabled:
                    content = "**理性10选股扫描完成**\n\n"
                    content += f"共选中 {count} 只股票（长线 {long_term_count} 只 + 短线 {short_term_count} 只）\n\n"

                    # 长线前3
                    long_term = [r for r in results if r.get("selection_type") == "long_term"][:3]
                    if long_term:
                        content += "**长线精选（前3）:**\n"
                        for i, stock in enumerate(long_term):
                            content += f"{i + 1}. {stock.get('code', 'N/A')} {stock.get('name', 'N/A')} - 长线得分: {stock.get('long_final', 0):.1f}\n"

                    # 短线前3
                    short_term = [r for r in results if r.get("selection_type") == "short_term"][:3]
                    if short_term:
                        content += "\n**短线精选（前3）:**\n"
                        for i, stock in enumerate(short_term):
                            content += f"{i + 1}. {stock.get('code', 'N/A')} {stock.get('name', 'N/A')} - 短线得分: {stock.get('short_final', 0):.1f}\n"

                    await alert.send_alert(
                        alert_type=AlertType.SIGNAL,
                        level=AlertLevel.INFO,
                        title="理性10选股扫描结果",
                        content=content,
                        data={
                            "总数": str(count),
                            "长线": str(long_term_count),
                            "短线": str(short_term_count),
                        },
                    )
            except Exception as push_e:
                logger.warning(f"[ReportScheduler] 理性10选股飞书推送失败(非致命): {push_e}")

        # 保存结果到数据库（可选）
        try:
            _save_scan_result_to_db("rational", results)
        except Exception as db_e:
            logger.warning(f"[ReportScheduler] 扫描结果DB存储失败(非致命): {db_e}")

    except Exception as e:
        logger.error(f"[ReportScheduler] 理性10选股扫描失败: {e}")
