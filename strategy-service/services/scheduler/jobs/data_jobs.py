"""定时任务 — 数据类：日行情刷新 / 收盘归总。"""

import asyncio
import time

from sqlalchemy import text

from shared.structured_log import get_logger

logger = get_logger("services.scheduler.jobs")


async def daily_data_refresh():
    """日行情刷新：拉取当日K线、更新数据库"""
    t0 = time.monotonic()
    logger.info("[定时任务] 执行日行情刷新")
    try:
        from core.config import settings

        from services.data_service import DataService

        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
        if hasattr(ds, "sync_daily_data"):
            # sync_daily_data 是同步方法，用 to_thread 避免 "await dict" 报错
            await asyncio.to_thread(ds.sync_daily_data)  # type: ignore[misc]
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 日行情刷新完成",
                duration_ms=round(duration_ms, 1),
            )
        else:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 日行情刷新跳过(无sync_daily_data方法)",
                duration_ms=round(duration_ms, 1),
            )
    except Exception as e:
        duration_ms = (time.monotonic() - t0) * 1000
        logger.error(
            "[定时任务] 日行情刷新失败",
            error=str(e),
            duration_ms=round(duration_ms, 1),
        )


async def daily_close_settle():
    """收盘归总：市值快照、收益结算写入数据库"""
    t0 = time.monotonic()
    logger.info("[定时任务] 执行收盘归总")
    try:
        from datetime import date, datetime

        from core.config import settings
        from models.database import get_db_session

        from services.data_service import DataService

        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)

        # 获取股票池行情
        stock_pool = ds.get_stock_pool(limit=50) if hasattr(ds, "get_stock_pool") else []
        indices = ds.get_index_realtime_quote() if hasattr(ds, "get_index_realtime_quote") else []

        # 写入每日快照
        snapshot = {
            "date": date.today().isoformat(),
            "indices": {i.get("code", ""): i for i in indices} if indices else {},
            "stock_pool_count": len(stock_pool),
            "created_at": datetime.now().isoformat(),
        }

        # 尝试写入数据库
        try:
            import json

            with get_db_session() as db:
                # 2027-01-02 修复（同 sync_live_portfolio 守卫）：
                # ① 只有当日有 daily_quote 行情（交易日）才写快照，避免节假日重复前值；
                # ② 冲突时改为合并（data || :data）而不是整块覆盖，避免把 sync_live_portfolio
                #    17:10 写入的 accounts / sim001_qts_nav 覆盖掉（调度重试/顺延时会踩到）。
                has_today_quote = bool(
                    db.execute(
                        text("SELECT EXISTS(SELECT 1 FROM daily_quote WHERE trade_date = :d)"),
                        {"d": date.today().isoformat()},
                    ).scalar()
                )
                if not has_today_quote:
                    logger.info(
                        "[定时任务] 收盘归总跳过快照：当日无行情（非交易日或行情未更新）",
                        date=date.today().isoformat(),
                        stock_count=len(stock_pool),
                    )
                    return
                db.execute(
                    text(
                        "INSERT INTO daily_snapshots (date, data) VALUES (:d, CAST(:data AS jsonb)) "
                        "ON CONFLICT (date) DO UPDATE SET "
                        "data = daily_snapshots.data || CAST(:data AS jsonb)"
                    ),
                    {"d": date.today(), "data": json.dumps(snapshot, ensure_ascii=False)},
                )
                db.commit()
                duration_ms = (time.monotonic() - t0) * 1000
                logger.info(
                    "[定时任务] 收盘归总完成",
                    stock_count=len(stock_pool),
                    index_count=len(indices),
                    duration_ms=round(duration_ms, 1),
                )
        except Exception as db_e:
            logger.warning(
                "[定时任务] 收盘归总 DB写入失败（非致命）",
                error=str(db_e),
                stock_count=len(stock_pool),
            )
            duration_ms = (time.monotonic() - t0) * 1000
            logger.info(
                "[定时任务] 收盘归总完成（仅内存）",
                stock_count=len(stock_pool),
                duration_ms=round(duration_ms, 1),
            )

    except Exception as e:
        duration_ms = (time.monotonic() - t0) * 1000
        logger.error(
            "[定时任务] 收盘归总失败",
            error=str(e),
            duration_ms=round(duration_ms, 1),
        )
