"""Stock Insight 后台扫描任务与结果清理。"""

from datetime import datetime
from typing import Any

from core.config import settings
from services.data_service import DataService
from services.stock_insight_engine import get_stock_insight_engine

from shared.exceptions import StrategyExecutionError
from shared.structured_log import get_logger

from .state import _scan_results

logger = get_logger("api.stock_insight")


async def _execute_scan_task(
    scan_id: str,
    scan_type: str,
    top_n: int,
    owned_codes: list[str] | None = None,
    mode: str = "mainboard",
):
    """执行扫描任务（后台运行）"""
    try:
        # 更新状态为运行中
        _scan_results[scan_id]["status"] = "running"
        logger.info("开始执行扫描任务", scan_id=scan_id)

        # 初始化数据服务和引擎
        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
        engine = get_stock_insight_engine(ds)

        if not engine:
            raise StrategyExecutionError("选股引擎初始化失败", code="ENGINE_INIT_FAILED")

        # 根据扫描类型执行不同的算法
        stocks: list[dict[str, Any]] = []

        if scan_type == "mainboard":
            stocks = engine.scan_mainboard(top_n=top_n, owned_codes=owned_codes)
        elif scan_type == "rational":
            stocks = engine.scan_rational(top_n=top_n)
        elif scan_type == "ml":
            stocks = engine.scan_ml(mode=mode, top_n=top_n)
        else:
            raise StrategyExecutionError(f"不支持的扫描类型: {scan_type}", code="INVALID_SCAN_TYPE")

        # 更新结果
        _scan_results[scan_id].update(
            {
                "status": "completed",
                "completed_at": datetime.now().isoformat(),
                "total_stocks": len(stocks),
                "stocks": stocks,
                "error": None,
            }
        )

        logger.info("扫描任务完成", scan_id=scan_id, count=len(stocks))

    except StrategyExecutionError as e:
        logger.error("扫描任务失败", scan_id=scan_id, error=str(e))
        _scan_results[scan_id].update(
            {
                "status": "failed",
                "completed_at": datetime.now().isoformat(),
                "total_stocks": 0,
                "stocks": None,
                "error": str(e),
            }
        )
    except Exception as e:
        logger.error("扫描任务意外失败", scan_id=scan_id, error=str(e))
        _scan_results[scan_id].update(
            {
                "status": "failed",
                "completed_at": datetime.now().isoformat(),
                "total_stocks": 0,
                "stocks": None,
                "error": str(e),
            }
        )


async def _execute_real_time_scan(engine, scan_type: str, limit: int) -> list[dict[str, Any]]:
    """执行实时扫描"""
    try:
        if scan_type == "mainboard":
            stocks: list[dict[str, Any]] = engine.scan_mainboard(top_n=limit)
        elif scan_type == "rational":
            stocks = engine.scan_rational(top_n=limit)
        elif scan_type == "ml":
            stocks = engine.scan_ml(mode="mainboard", top_n=limit)
        else:
            stocks = []

        return stocks

    except Exception as e:
        logger.error("实时扫描失败", scan_type=scan_type, error=str(e))
        return []


def cleanup_old_scans():
    """清理旧的扫描结果"""
    try:
        current_time = datetime.now()
        scan_ids_to_remove: list[str] = []

        for scan_id, result in _scan_results.items():
            created_at = datetime.fromisoformat(result["created_at"])
            age_hours = (current_time - created_at).total_seconds() / 3600

            # 清理24小时前的扫描结果
            if age_hours > 24:
                scan_ids_to_remove.append(scan_id)

        for scan_id in scan_ids_to_remove:
            del _scan_results[scan_id]

        if scan_ids_to_remove:
            logger.info("清理旧的扫描结果", count=len(scan_ids_to_remove))

    except Exception as e:
        logger.warning("清理扫描结果失败", error=str(e))
