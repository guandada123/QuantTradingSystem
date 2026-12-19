"""回测 API 路由 — 回测执行与结果查询。"""

import logging
import traceback

from fastapi import APIRouter, Request
from models.database import get_db_session
from models.enums import StrategyName
from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine
from services.backtest_stats import summarize_trade_statistics
from services.cost_sensitivity import summarize_cost_sensitivity
from services.data_fetcher import fetch_kline_eastmoney, fetch_kline_tencent
from services.result_persistence import ResultPersistence

from .helpers import _build_response_metrics, _convert_trades, _run_sync_with_timeout
from .schemas import BacktestRunRequest

logger = logging.getLogger(__name__)

router = APIRouter()

# DB 持久化服务 — 将回测结果保存到 backtest_results 表 (#136, #CODE-02)
_persistence = ResultPersistence()


@router.post("/run")
async def run_backtest(request: Request):
    """执行单/多策略回测（V2引擎）

    前端发送格式（兼容多种）:
    {
      "ts_code": "000333.SZ",
      "strategy": "ma-cross",  // 或 "strategies": ["ma-cross", "breakout"]
      "start_date": "2025-06-12",  // YYYY-MM-DD
      "end_date": "2026-06-12",
      "initial_cash": 100000.0,
      "params": {"slippage": 0.001, "commission_rate": 0.00025}
    }
    """
    try:
        body = await request.json()
    except Exception:
        return {"success": False, "error": "请求体JSON解析失败"}

    # Pydantic 参数校验
    try:
        p = BacktestRunRequest(**body)
    except Exception as e:
        return {"success": False, "error": f"参数校验失败: {e}"}

    ts_code = p.ts_code
    start_date = p.start_date  # YYYYMMDD
    end_date = p.end_date

    # 策略兼容：strategy（单值）或 strategies（数组）
    strategies = p.strategies or [p.strategy]
    if not strategies:
        return {"success": False, "error": "请选择至少一个策略"}

    # 资金和费率参数
    initial_cash = p.initial_cash or p.cash or 100000.0
    params = p.params
    slippage = params.get("slippage", 0.001)
    commission_rate = params.get("commission_rate", 0.00025)
    benchmark = p.benchmark

    # 构建策略参数（过滤掉全局配置键，按策略名分组传递给引擎）
    strategy_params: dict[str, dict] = {}
    for s in strategies:
        strat_p = {k: v for k, v in params.items() if k not in ("slippage", "commission_rate")}
        if strat_p:
            strategy_params[s] = strat_p

    results = []
    last_bt_id = None

    # ── 数据预处理函数（所有策略共享同份行情数据，避免重复抓取） ──
    def _normalize(rows: list[dict]) -> list[dict]:
        norm = []
        for r in rows or []:
            td = str(r.get("trade_date", "")).replace("-", "")
            if not td:
                continue
            norm.append(
                {
                    "trade_date": td,
                    "open": float(r.get("open", 0)),
                    "close": float(r.get("close", 0)),
                    "high": float(r.get("high", 0)),
                    "low": float(r.get("low", 0)),
                    "vol": int(float(r.get("vol", 0))),
                    "amount": float(r.get("amount", 0)),
                }
            )
        return norm

    # ── 行情数据抓取（一次抓取，多策略共用） ──
    pre_data = None
    bench_data = None
    try:
        pre_data = await _run_sync_with_timeout(
            fetch_kline_tencent,
            15,
            ts_code,
            start_date,
            end_date,
        )
        if not pre_data:
            pre_data = await _run_sync_with_timeout(
                fetch_kline_eastmoney,
                15,
                ts_code,
                start_date,
                end_date,
            )

        if benchmark:
            bench_data = await _run_sync_with_timeout(
                fetch_kline_tencent,
                15,
                benchmark,
                start_date,
                end_date,
            )
            if not bench_data:
                bench_data = await _run_sync_with_timeout(
                    fetch_kline_eastmoney,
                    15,
                    benchmark,
                    start_date,
                    end_date,
                )
    except Exception:
        logger.error(f"K线数据抓取失败: {traceback.format_exc()}")

    data_arg = {ts_code: _normalize(pre_data)} if pre_data else None
    bench_arg = _normalize(bench_data) if bench_data else None

    if not data_arg:
        return {"success": False, "error": "无法获取行情数据，请检查网络或换一只股票再试"}

    # ── 创建唯一引擎实例（所有策略共享，避免重复初始化 + 重复抓数据） ──
    engine = EnhancedBacktestEngine(
        BacktestConfig(
            ts_codes=[ts_code],
            strategies=[strategies[0]],  # 占位；回测前会替换为当前策略
            start_date=start_date,
            end_date=end_date,
            initial_cash=float(initial_cash),
            slippage=float(slippage),
            commission_rate=float(commission_rate),
            benchmark=benchmark,
        )
    )

    for strategy in strategies:
        try:
            engine.config.strategies = [strategy]
            result = await _run_sync_with_timeout(
                engine.run,
                30,
                data=data_arg,
                benchmark_data=bench_arg,
                strategy_params=strategy_params if strategy_params else None,
            )
        except Exception:
            logger.error(f"回测引擎执行失败 [{strategy}]: {traceback.format_exc()}")
            continue

        # 转换 equity_curve 为前端期望格式 [[date, nav], ...]
        equity_curve = (
            [[d["date"], d["nav"]] for d in result.equity_curve] if result.equity_curve else []
        )
        benchmark_curve = (
            [[d["date"], d.get("benchmark_nav", 1.0)] for d in result.equity_curve]
            if result.equity_curve
            else []
        )
        drawdown_curve = (
            [[d["date"], d.get("drawdown", 0.0)] for d in result.equity_curve]
            if result.equity_curve
            else []
        )

        # 转换 trades 为前端期望格式
        trades = _convert_trades(result.trades)

        result_dict = {
            "strategy": strategy,
            "ts_code": ts_code,
            "metrics": _build_response_metrics(
                total_return=result.total_return,
                annual_return=result.annual_return,
                sharpe_ratio=result.sharpe_ratio,
                max_drawdown=result.max_drawdown,
                win_rate=result.win_rate,
                profit_loss_ratio=result.profit_factor,
                total_trades=result.total_trades,
                alpha=result.alpha,
                beta=result.beta,
                volatility=result.volatility,
                calmar_ratio=result.calmar_ratio,
                sortino_ratio=result.sortino_ratio,
            ),
            "equity_curve": equity_curve,
            "benchmark_curve": benchmark_curve,
            "drawdown_curve": drawdown_curve,
            "monthly_returns": result.monthly_returns or [],
            "trades": trades,
            # 3-4：bootstrap 95%CI（expectancy/win_rate）+ Monte Carlo 路径分布；n<2 时为 None
            "statistics": summarize_trade_statistics(result.trades),
            # 3-5：commission×slippage 成本敏感性矩阵 + 收益转负临界点（基于已执行成交重算）
            "cost_sensitivity": summarize_cost_sensitivity(
                result.trades,
                initial_cash=float(initial_cash),
                base_total_return=result.total_return,
                base_commission_rate=float(commission_rate),
                base_slippage=float(slippage),
            ),
            # 3-6：独立 Decimal 账本重算对账（每次回测自检结果）
            "ledger_reconciliation": getattr(result, "ledger_reconciliation", {}),
            "data_source": "tencent",
        }

        # ========== DB 持久化 ==========
        bt_id = _persistence.save(
            strategy, ts_code, start_date, end_date, float(initial_cash), result, result_dict
        )
        if bt_id:
            result_dict["backtest_id"] = bt_id
            last_bt_id = bt_id

        results.append(result_dict)

    if not results:
        return {"success": False, "error": "所有策略回测均失败，请检查网络或换一只股票再试"}

    if len(results) == 1:
        return {"success": True, "data": results[0]}

    # 多策略：附带对比
    return {"success": True, "data": results[0], "comparison": results}


@router.get("/")
async def list_backtest_results(
    limit: int = 20,
    strategy: StrategyName | None = None,
):
    """列出最近回测结果（从数据库读取）"""
    try:
        from repositories.backtest_repo import get_backtest_history

        with get_db_session() as db:
            history = get_backtest_history(db, limit=limit, strategy_name=strategy)

        return {"success": True, "data": {"backtests": history, "total": len(history)}}
    except Exception as e:
        logger.warning(f"读取回测历史失败: {e}")
        return {"success": True, "data": {"backtests": [], "total": 0}}


@router.get("/status")
async def backtest_status():
    """回测服务状态"""
    return {"success": True, "data": {"status": "available", "engine": "enhanced_v2"}}


@router.get("/{backtest_id}")
async def get_backtest_detail(backtest_id: str):
    """按 ID 查询单条回测结果详情"""
    try:
        from repositories.backtest_repo import get_backtest_result_with_details

        with get_db_session() as db:
            bt = get_backtest_result_with_details(db, backtest_id)

        if bt is None:
            return {"success": False, "error": f"回测记录不存在: {backtest_id}"}

        # 展开 backtest_details 中的 curves 和 trades（与 POST /run 响应格式对齐）
        details = bt.pop("backtest_details", {}) or {}
        response_data = {
            **bt,
            "equity_curve": details.get("equity_curve", []),
            "benchmark_curve": details.get("benchmark_curve", []),
            "drawdown_curve": details.get("drawdown_curve", []),
            "monthly_returns": details.get("monthly_returns", []),
            "trades": details.get("trades", []),
            "statistics": details.get("statistics"),
            "cost_sensitivity": details.get("cost_sensitivity"),
            "ledger_reconciliation": details.get("ledger_reconciliation"),
        }
        # 将基础指标也放入 metrics 字段
        response_data["metrics"] = _build_response_metrics(
            total_return=bt.get("total_return"),
            annual_return=bt.get("annual_return"),
            sharpe_ratio=bt.get("sharpe_ratio"),
            max_drawdown=bt.get("max_drawdown"),
            win_rate=bt.get("win_rate"),
            profit_loss_ratio=bt.get("profit_loss_ratio"),
            total_trades=bt.get("total_trades"),
            alpha=details.get("alpha"),
            beta=details.get("beta"),
            volatility=details.get("volatility"),
            calmar_ratio=details.get("calmar_ratio"),
            sortino_ratio=details.get("sortino_ratio"),
        )

        return {"success": True, "data": response_data}
    except Exception as e:
        logger.error(f"查询回测详情失败: {e}")
        return {"success": False, "error": "查询回测详情失败"}
