"""报告调度 — 数据质量检查任务（更新 Prometheus 指标）。"""

from datetime import date, datetime, time

from sqlalchemy import text

from shared.logging_config import get_logger
from shared.trading_calendar import CN_TZ, to_beijing

logger = get_logger("services.report_scheduler")


def _coerce_trade_date(value: object) -> date | None:
    """把 SQL 返回值（PostgreSQL date / datetime / YYYYMMDD / YYYY-MM-DD）统一为 date。

    2026-12-17 修复：PostgreSQL `MAX(trade_date)` 对 DATE 列返回 datetime.date，
    str(date) 为 'YYYY-MM-DD'，原实现按 '%Y%m%d' 解析必然 ValueError，导致整个
    Prometheus 指标更新块被内层 except 以 debug 级静默吞掉（任务日志仍报“完成”）。
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"无法解析 trade_date: {value!r}")


async def _job_data_quality_check():
    """数据质量检查：更新 Prometheus 指标（此前指标定义了但从无定时更新 — v2.2 修复）"""
    import time as _time

    t0 = _time.monotonic()
    logger.info("[ReportScheduler] 执行数据质量检查")
    try:
        from models.database import get_db_session

        with get_db_session() as db:
            # 检查 daily_quote 最新数据时间（新鲜度）
            row = db.execute(text("SELECT MAX(trade_date) FROM daily_quote")).fetchone()
            latest_raw = row[0] if row else None
            latest_trade_date = _coerce_trade_date(latest_raw)

            # 检查数据空窗（连续缺失天数）
            row2 = db.execute(
                text("SELECT COUNT(*) FROM daily_quote WHERE trade_date IS NULL OR close IS NULL")
            ).fetchone()
            null_count = row2[0] if row2 else 0

            # 更新 Prometheus 指标
            try:
                from services.data_quality import (
                    data_anomaly_count,
                    data_freshness_seconds,
                    data_gap_count,
                    data_quality_score,
                    source_online,
                )

                # 新鲜度（秒）：按北京时间当前时刻 - 最新交易日 00:00
                if latest_trade_date:
                    now_bj = to_beijing()
                    latest_close_dt = datetime.combine(latest_trade_date, time.min, tzinfo=CN_TZ)
                    delta = max(0.0, (now_bj - latest_close_dt).total_seconds())
                    data_freshness_seconds.labels(data_source="daily_quote").set(delta)

                # 数据缺口
                data_gap_count.labels(data_source="daily_quote", symbol="all").set(null_count)

                # 质量评分（0-100）：新鲜度 + 完整性
                if latest_trade_date:
                    days_behind = max(0, (to_beijing().date() - latest_trade_date).days)
                    score = max(0, 100 - days_behind * 10 - null_count)
                    data_quality_score.labels(data_source="daily_quote").set(score)

                # 数据源在线状态
                source_online.labels(source_name="daily_quote_postgres").set(1)

                # 异常计数（按需统计）
                anomaly_cnt = null_count
                if anomaly_cnt > 0:
                    data_anomaly_count.labels(
                        data_source="daily_quote", anomaly_type="null_value"
                    ).inc(anomaly_cnt)

            except ImportError:
                logger.debug("[ReportScheduler] data_quality 指标模块未就绪")
            except Exception as metric_e:
                # 指标更新是本任务唯一目的，失败必须可见（原 debug 级曾掩盖日期解析 bug）
                logger.warning(f"[ReportScheduler] Prometheus 指标更新失败: {metric_e}")

        duration_ms = (_time.monotonic() - t0) * 1000
        logger.info(
            "[ReportScheduler] 数据质量检查完成",
            latest_date=str(latest_trade_date),
            null_count=null_count,
            duration_ms=round(duration_ms, 1),
        )

    except Exception as e:
        logger.error(f"[ReportScheduler] 数据质量检查失败: {e}")
