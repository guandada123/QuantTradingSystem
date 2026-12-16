"""
回测API路由 v2（门面） - 对接 EnhancedBacktestEngine (backtest_engine_v2)
前端 dashboard/backtest.html 通过 POST /api/v1/backtest/run JSON body 调用

前端请求格式兼容：{ts_code, strategy, strategies, start_date, end_date, initial_cash/cash, params: {slippage, commission_rate}}

实现拆分至：
- schemas.py：BacktestRequestBase / BacktestRunRequest / WalkForwardRequest
- helpers.py：_run_sync_with_timeout / _build_response_metrics / _convert_trades
- routes_run.py：run_backtest / list_backtest_results / backtest_status / get_backtest_detail
- routes_walk_forward.py：list_param_grids / run_walk_forward / list_walkforward_results /
  get_walkforward_detail

外部导入路径 ``api.backtest_v2.{router, BacktestRunRequest, WalkForwardRequest, ...}`` 保持不变。
"""

from fastapi import APIRouter

from .helpers import _build_response_metrics, _convert_trades, _run_sync_with_timeout
from .routes_run import _persistence
from .routes_run import router as _run_router
from .routes_walk_forward import router as _wf_router
from .schemas import BacktestRequestBase, BacktestRunRequest, WalkForwardRequest

router = APIRouter()
router.include_router(_run_router)
router.include_router(_wf_router)

__all__ = [
    "BacktestRequestBase",
    "BacktestRunRequest",
    "WalkForwardRequest",
    "_build_response_metrics",
    "_convert_trades",
    "_persistence",
    "_run_sync_with_timeout",
    "router",
]
