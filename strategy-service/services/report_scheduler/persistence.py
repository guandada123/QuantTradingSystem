"""报告调度 — 报告/扫描结果落库与报告日期规整。"""

import re

from models.database import get_db_session
from sqlalchemy import text

from shared.logging_config import get_logger

logger = get_logger("services.report_scheduler")


def _save_scan_result_to_db(scan_type: str, results: list) -> bool:
    """保存选股扫描结果到数据库"""
    import json

    try:
        from datetime import datetime

        with get_db_session() as db:
            scan_time = datetime.now()

            # 创建扫描结果表（如果不存在）
            db.execute(
                text("""
                CREATE TABLE IF NOT EXISTS stock_insight_scans (
                    id SERIAL PRIMARY KEY,
                    scan_type VARCHAR(50) NOT NULL,
                    scan_time TIMESTAMP NOT NULL,
                    total_count INTEGER NOT NULL,
                    results_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            )

            # 插入扫描结果
            db.execute(
                text("""INSERT INTO stock_insight_scans (scan_type, scan_time, total_count, results_json)
                   VALUES (:scan_type, :scan_time, :total_count, :results_json)"""),
                {
                    "scan_type": scan_type,
                    "scan_time": scan_time,
                    "total_count": len(results) if results else 0,
                    "results_json": json.dumps(results, ensure_ascii=False) if results else "[]",
                },
            )
            db.commit()
            logger.info(f"[ReportScheduler] {scan_type} 扫描结果已保存到数据库")
        return True
    except Exception as e:
        logger.warning(f"[ReportScheduler] 扫描结果DB保存失败: {e}")
        return False


def _normalize_report_date(raw) -> str:
    """把报告日期规整为 `date` 列可接受的 YYYY-MM-DD。

    背景（2026-10-11 审计 P1-8）：月报的 report_date 是 `2026-09` 这类**月份标签**，
    直接 [:10] 后入库仍非法 → `InvalidDatetimeFormat`，月报**每月必失败且不落库**
    （2026-09-30 15:45 实测）。月份标签统一落到当月首日；无法识别时显式告警并回退今日，
    绝不把非法值静默塞进 DB。
    """
    s = str(raw or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return f"{s}-01"
    logger.warning(f"[ReportScheduler] report_date 非法，回退今日: {raw!r}")
    from datetime import date as _dt_date

    return _dt_date.today().isoformat()


def _save_report_to_db(report):
    """保存报告到 backtest_reports 表"""
    import json

    try:
        with get_db_session() as db:
            report_date = report.get("report_date") or None

            db.execute(
                text("""INSERT INTO backtest_reports (report_type, report_date, ts_codes, strategy_count,
                   strategies_covered, summary, detail_content, push_success)
                   VALUES (:type, :date, :codes, :count, :covered, :summary, :content, :push)"""),
                {
                    "type": report["report_type"],
                    "date": _normalize_report_date(report_date),
                    "codes": [s["ts_code"] for s in report.get("top_strategies", [])[:10]],
                    "count": report["backtest_count"],
                    "covered": json.dumps(
                        report.get("top_strategies", [])[:10], ensure_ascii=False
                    ),
                    "summary": json.dumps(report.get("summary", {}), ensure_ascii=False),
                    "content": report.get("markdown", ""),
                    "push": True,
                },
            )
            db.commit()
            logger.info("[ReportScheduler] 报告已保存到数据库")
        return True
    except Exception as e:
        logger.warning(f"[ReportScheduler] DB保存失败: {e}")
        return False
