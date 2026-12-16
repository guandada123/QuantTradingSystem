"""回测 API 路由 — Walk-Forward 前进分析。"""

import asyncio
import logging
import traceback

from fastapi import APIRouter, Request
from models.database import get_db_session
from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine
from services.param_grids import DEFAULT_PARAM_GRIDS

from .helpers import _run_sync_with_timeout
from .schemas import WalkForwardRequest

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/walk-forward/param-grids")
async def list_param_grids(strategy: str | None = None):
    """获取 Walk-Forward 可用参数网格定义

    Args:
        strategy: 可选，按策略名筛选（ma-cross / breakout / rsi / macd / kdj / vwm / bollinger / adx / obv / vbm / vpb / combo-vwm-bbr）

    Returns:
        参数网格字典，未传入 strategy 时返回所有策略的网格
    """
    if strategy:
        from services.param_grids import get_default_param_grid

        grid = get_default_param_grid(strategy)
        if not grid:
            return {
                "success": False,
                "error": f"未知策略 '{strategy}'，可用策略: {', '.join(DEFAULT_PARAM_GRIDS.keys())}",
            }
        return {"success": True, "data": {strategy: grid}}
    return {"success": True, "data": DEFAULT_PARAM_GRIDS}


@router.post("/walk-forward")
async def run_walk_forward(request: Request):
    """执行真实 Walk-Forward 前进分析"""
    try:
        body = await request.json()
    except Exception:
        return {"success": False, "error": "请求体JSON解析失败"}

    # Pydantic 参数校验
    try:
        p = WalkForwardRequest(**body)
    except Exception as e:
        return {"success": False, "error": f"参数校验失败: {e}"}

    ts_code = p.ts_code
    strategy = p.strategy
    start_date = p.start_date
    end_date = p.end_date

    params = p.params
    config = BacktestConfig(
        ts_codes=[ts_code],
        strategies=[strategy],
        start_date=start_date,
        end_date=end_date,
        initial_cash=float(p.initial_cash or p.cash or 100000),
        slippage=float(params.get("slippage", 0.001)),
        commission_rate=float(params.get("commission_rate", 0.00025)),
        benchmark=p.benchmark,
    )

    try:
        engine = EnhancedBacktestEngine(config)
        wf = await _run_sync_with_timeout(
            engine.walk_forward,
            60,
            ts_code=ts_code,
            strategy=strategy,
            train_days=p.train_days,
            test_days=p.test_days,
            step_days=p.step_days,
            param_grid=p.param_grid,
        )
    except Exception as e:
        if isinstance(e, asyncio.TimeoutError):
            logger.error(f"Walk-Forward超时 [{strategy}]: 超过60秒")
            return {"success": False, "error": "Walk-Forward执行超时，请缩短回测范围"}
        logger.error(f"Walk-Forward执行失败 [{strategy}]: {traceback.format_exc()}")
        return {"success": False, "error": "Walk-Forward执行失败，请检查数据源或参数"}

    if wf.get("error"):
        return {"success": False, "error": wf.get("error")}

    windows = []
    for idx, w in enumerate(wf.get("windows", [])):
        windows.append(
            {
                "window": f"W{idx + 1}",
                "train_start": w.get("train_start"),
                "train_end": w.get("train_end"),
                "test_start": w.get("test_start"),
                "test_end": w.get("test_end"),
                "best_params": w.get("best_params", {}),
                "train_sharpe": round(float(w.get("train_sharpe") or 0), 4),
                "test_sharpe": round(float(w.get("test_sharpe") or 0), 4),
                "train_return": round(float(w.get("train_return") or 0), 6),
                "test_return": round(float(w.get("test_return") or 0), 6),
                "test_max_dd": round(float(w.get("test_max_dd") or 0), 6),
            }
        )

    # ========== DB 持久化 ==========
    try:
        from repositories.walkforward_repo import save_walkforward_result

        with get_db_session() as db:
            wf_id = save_walkforward_result(
                db,
                strategy_name=strategy,
                ts_code=ts_code,
                start_date=start_date,
                end_date=end_date,
                train_days=p.train_days,
                test_days=p.test_days,
                step_days=p.step_days,
                param_grid=p.param_grid,
                initial_cash=float(p.initial_cash or p.cash or 100000),
                slippage=float(params.get("slippage", 0.001)),
                commission_rate=float(params.get("commission_rate", 0.00025)),
                benchmark=p.benchmark,
                windows=windows,
                overall_test_return=wf.get("overall_test_return", 0),
                overfit_ratio=wf.get("overfit_ratio", 0),
                num_windows=len(windows),
            )
    except Exception as e:
        logger.warning(f"Walk-Forward结果持久化失败: {e}")
        wf_id = None

    response_data = {
        "strategy": strategy,
        "windows": windows,
        "overall_test_return": round(float(wf.get("overall_test_return") or 0), 6),
        "overfit_ratio": round(float(wf.get("overfit_ratio") or 0), 4),
        "num_windows": len(windows),
        "data_source": "tencent",
    }
    if wf_id:
        response_data["wf_id"] = wf_id

    return {"success": True, "data": response_data}


@router.get("/walk-forward/results")
async def list_walkforward_results(
    limit: int = 20,
    strategy: str | None = None,
):
    """列出 Walk-Forward 分析历史（从数据库读取）"""
    try:
        from repositories.walkforward_repo import get_walkforward_history

        with get_db_session() as db:
            history = get_walkforward_history(db, limit=limit, strategy_name=strategy)

        return {"success": True, "data": {"results": history, "total": len(history)}}
    except Exception as e:
        logger.warning(f"读取Walk-Forward历史失败: {e}")
        return {"success": True, "data": {"results": [], "total": 0}}


@router.get("/walk-forward/results/{wf_id}")
async def get_walkforward_detail(wf_id: str):
    """按 ID 查询 Walk-Forward 完整结果（含窗口详情）"""
    try:
        from repositories.walkforward_repo import get_walkforward_detail

        with get_db_session() as db:
            detail = get_walkforward_detail(db, wf_id)

        if detail is None:
            return {"success": False, "error": f"Walk-Forward记录不存在: {wf_id}"}

        return {"success": True, "data": detail}
    except Exception as e:
        logger.error(f"查询Walk-Forward详情失败: {e}")
        return {"success": False, "error": "查询Walk-Forward详情失败"}
