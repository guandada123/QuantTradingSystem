"""定时任务 — 信号类：信号胜率对账（3-1b，T+1/T+3/T+5 结算）。"""

import asyncio
import time

from shared.structured_log import get_logger

logger = get_logger("services.scheduler.jobs")


async def settle_signal_outcomes():
    """信号胜率对账：读取 signal_log，按 daily_quote 结算 T+1/T+3/T+5 并 upsert signal_outcomes。"""
    t0 = time.monotonic()
    logger.info("[定时任务] 执行信号胜率对账")
    try:
        from models.database import get_db_session

        from services.signal_outcomes import settle_signal_outcomes as _settle

        def _run():
            with get_db_session() as db:
                return _settle(db)

        result = await asyncio.to_thread(_run)
        duration_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "[定时任务] 信号胜率对账完成",
            count=result.get("rows_inserted", 0) + result.get("rows_updated", 0),
            duration_ms=round(duration_ms, 1),
        )
        return result
    except Exception as e:  # noqa: BLE001
        duration_ms = (time.monotonic() - t0) * 1000
        logger.error(
            "[定时任务] 信号胜率对账失败",
            error=str(e),
            duration_ms=round(duration_ms, 1),
        )
        return {"status": "error", "error": type(e).__name__}
