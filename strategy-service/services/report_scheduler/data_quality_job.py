"""报告调度 — 数据质量检查任务：复用 DataQualityMonitor 统一更新 Prometheus 指标。

2026-12-17 修复：原实现自建一套简化 SQL/日期解析 + 指标更新，因 PostgreSQL DATE 列
返回 datetime.date 被 `%Y%m%d` 解析抛 ValueError，且被内层 except 以 debug 级静默吞掉
（任务日志仍报“完成”），指标更新从未生效；同时其简化评分公式会覆盖完整监控器
DataQualityMonitor（每 5 分钟 run_loop）写入的准确指标。现改为直接委托
DataQualityMonitor.run_check()，保证同一指标只有单一真源。
"""

import time

from shared.logging_config import get_logger

logger = get_logger("services.report_scheduler")


async def _job_data_quality_check():
    """数据质量检查：触发 DataQualityMonitor.run_check() 更新 Prometheus 指标。"""
    t0 = time.monotonic()
    logger.info("[ReportScheduler] 执行数据质量检查")
    try:
        from services.data_quality import monitor

        result = await monitor.run_check()
        checks = result.get("checks", []) if isinstance(result, dict) else []
        passed = sum(1 for c in checks if c.get("passed") is True)
        logger.info(
            "[ReportScheduler] 数据质量检查完成",
            overall_score=result.get("overall_score") if isinstance(result, dict) else None,
            passed=f"{passed}/{len(checks)}",
            duration_ms=round((time.monotonic() - t0) * 1000, 1),
        )
    except Exception as e:
        logger.error(f"[ReportScheduler] 数据质量检查失败: {e}")
