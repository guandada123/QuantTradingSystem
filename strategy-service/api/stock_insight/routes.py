"""Stock Insight API 路由：触发扫描、查询结果、类型列表与健康检查。"""

import uuid
from datetime import datetime

from core.config import settings
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from services.data_service import DataService
from services.stock_insight_engine import get_stock_insight_engine

from shared.exceptions import StrategyException, StrategyExecutionError
from shared.structured_log import get_logger

from .schemas import LatestResult, ScanRequest, ScanResult
from .state import _scan_results
from .tasks import _execute_real_time_scan, _execute_scan_task

logger = get_logger("api.stock_insight")

router = APIRouter()


@router.post("/scan", response_model=ScanResult)
async def trigger_stock_scan(request: ScanRequest, background_tasks: BackgroundTasks):
    """
    触发Stock Insight选股扫描

    支持三种扫描类型：
    - mainboard: 主板精选（惩罚机制+板块去重）
    - rational: 理性10选股（长线5只+短线5只）
    - ml: ML增强扫描（两阶段回退+ML预测）

    示例请求：
    ```json
    {
        "scan_type": "mainboard",
        "top_n": 10,
        "owned_codes": ["600519", "000858"],
        "mode": "mainboard"
    }
    ```
    """
    scan_id = str(uuid.uuid4())
    created_at = datetime.now().isoformat()

    # 初始化结果存储
    _scan_results[scan_id] = {
        "scan_id": scan_id,
        "scan_type": request.scan_type,
        "status": "pending",
        "created_at": created_at,
        "completed_at": None,
        "total_stocks": 0,
        "stocks": None,
        "error": None,
    }

    # 在后台执行扫描任务
    background_tasks.add_task(
        _execute_scan_task,
        scan_id=scan_id,
        scan_type=request.scan_type,
        top_n=request.top_n,
        owned_codes=request.owned_codes,
        mode=request.mode or "mainboard",
    )

    logger.info("创建扫描任务", scan_id=scan_id, scan_type=request.scan_type)

    return ScanResult(
        scan_id=scan_id, scan_type=request.scan_type, status="pending", created_at=created_at
    )


@router.get("/results/{scan_id}", response_model=ScanResult)
async def get_scan_result(scan_id: str):
    """
    查询扫描结果

    根据scan_id获取扫描任务的执行结果
    """
    if scan_id not in _scan_results:
        raise HTTPException(status_code=404, detail=f"扫描任务不存在: {scan_id}")

    result = _scan_results[scan_id]

    # 如果任务还在运行，检查是否超时
    if result["status"] == "running":
        created_time = datetime.fromisoformat(result["created_at"])
        elapsed = (datetime.now() - created_time).total_seconds()

        if elapsed > 300:  # 5分钟超时
            result["status"] = "failed"
            result["error"] = "扫描任务执行超时"
            result["completed_at"] = datetime.now().isoformat()
            logger.warning("扫描任务超时", scan_id=scan_id, elapsed_seconds=elapsed)

    return ScanResult(**result)


@router.get("/latest", response_model=LatestResult)
async def get_latest_scan_results(
    scan_type: str = Query(default="mainboard", description="扫描类型: mainboard/rational/ml"),
    limit: int = Query(default=10, ge=1, le=50, description="返回股票数量"),
):
    """
    获取最新选股结果

    返回最近一次成功的扫描结果
    """
    try:
        # 查找最近的成功扫描
        latest_scan = None
        latest_time = None

        for scan_id, result in _scan_results.items():
            if (
                result["scan_type"] == scan_type
                and result["status"] == "completed"
                and result["stocks"]
            ):
                completed_at = result["completed_at"]
                if completed_at and (latest_time is None or completed_at > latest_time):
                    latest_time = completed_at
                    latest_scan = result

        if latest_scan:
            stocks = latest_scan["stocks"][:limit]
            return LatestResult(
                scan_type=scan_type,
                timestamp=latest_scan["completed_at"],
                stocks=stocks,
                total=len(stocks),
            )

        # 如果没有历史结果，执行实时扫描
        logger.info("无历史结果，执行实时扫描", scan_type=scan_type)

        # 初始化数据服务和引擎
        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
        engine = get_stock_insight_engine(ds)

        if not engine:
            raise StrategyExecutionError("选股引擎初始化失败", code="ENGINE_INIT_FAILED")

        # 执行实时扫描
        stocks = await _execute_real_time_scan(engine, scan_type, limit)

        return LatestResult(
            scan_type=scan_type,
            timestamp=datetime.now().isoformat(),
            stocks=stocks,
            total=len(stocks),
        )

    except HTTPException:
        raise
    except StrategyException as _exc:
        raise HTTPException(status_code=500, detail="选股引擎初始化失败") from _exc
    except Exception as e:
        logger.error("获取最新结果失败", scan_type=scan_type, error=str(e))
        raise HTTPException(status_code=500, detail=f"获取最新结果失败: {str(e)}") from e


@router.get("/types")
async def get_scan_types():
    """
    获取支持的扫描类型列表

    返回所有可用的选股算法类型
    """
    return {
        "code": 0,
        "data": [
            {
                "type": "mainboard",
                "name": "主板精选",
                "description": "基于惩罚机制和板块去重的主板精选算法",
                "parameters": {
                    "top_n": "返回股票数量(1-50)",
                    "owned_codes": "已持仓代码列表(可选)",
                },
            },
            {
                "type": "rational",
                "name": "理性10选股",
                "description": "长线5只(基本面+低波动) + 短线5只(动量+技术+量能)",
                "parameters": {"top_n": "返回股票数量(默认10)"},
            },
            {
                "type": "ml",
                "name": "ML增强扫描",
                "description": "两阶段回退筛选 + ML集成预测",
                "parameters": {
                    "top_n": "返回股票数量(1-50)",
                    "mode": "扫描模式: mainboard(主板)或all(全市场)",
                },
            },
        ],
    }


@router.get("/health")
async def health_check():
    """健康检查接口"""
    try:
        # 检查数据服务
        ds = DataService(tushare_token=settings.TUSHARE_TOKEN or None)

        # 检查引擎
        engine = get_stock_insight_engine(ds)

        return {
            "status": "healthy",
            "data_service": "available" if ds else "unavailable",
            "engine": "available" if engine else "unavailable",
            "active_scans": len([r for r in _scan_results.values() if r["status"] == "running"]),
            "total_results": len(_scan_results),
        }

    except Exception as e:
        logger.warning("健康检查异常", error=str(e))
        return {"status": "unhealthy", "error": str(e)}
