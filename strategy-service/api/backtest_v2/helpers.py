"""回测 API 响应构建与同步调用超时辅助。"""

import asyncio


async def _run_sync_with_timeout(func, timeout_secs: float, *args, **kwargs):
    """在 executor 中运行同步函数，带超时保护

    Args:
        func: 同步函数
        timeout_secs: 超时秒数
        args, kwargs: 传给 func 的参数

    Returns:
        func 的返回值

    Raises:
        asyncio.TimeoutError: 超时未返回
    """
    loop = asyncio.get_running_loop()
    return await asyncio.wait_for(
        loop.run_in_executor(None, lambda: func(*args, **kwargs)),
        timeout=timeout_secs,
    )


def _build_response_metrics(
    *,
    total_return=None,
    annual_return=None,
    sharpe_ratio=None,
    max_drawdown=None,
    win_rate=None,
    profit_loss_ratio=None,
    total_trades=None,
    alpha=None,
    beta=None,
    volatility=None,
    calmar_ratio=None,
    sortino_ratio=None,
) -> dict:
    """构建标准化的 metrics 响应字典（双字段别名）

    统一 POST /run 和 GET /{id} 的 metrics 格式。
    空值保持 None，非空值按 4 或 6 位小数舍入。
    """

    def _r6(v):
        return round(v, 6) if v is not None else None

    def _r4(v):
        return round(v, 4) if v is not None else None

    return {
        "total_return": _r6(total_return),
        "annual_return": _r6(annual_return),
        "sharpe": _r4(sharpe_ratio),
        "sharpe_ratio": _r4(sharpe_ratio),
        "max_drawdown": _r6(max_drawdown),
        "win_rate": _r6(win_rate),
        "profit_loss_ratio": _r4(profit_loss_ratio),
        "profit_factor": _r4(profit_loss_ratio),
        "trade_count": total_trades,
        "total_trades": total_trades,
        "alpha": _r6(alpha),
        "beta": _r6(beta),
        "volatility": _r6(volatility),
        "calmar_ratio": _r4(calmar_ratio),
        "sortino_ratio": _r4(sortino_ratio),
    }


def _convert_trades(trades: list) -> list[dict]:
    """将 TradeRecord 列表转换为前端期望的 dict 列表"""
    result = []
    for t in trades:
        result.append(
            {
                "date": t.date,
                "stock": t.ts_code,
                "direction": "买入" if t.direction == "BUY" else "卖出",
                "price": round(t.price, 2),
                "quantity": t.quantity,
                "amount": round(t.amount, 2),
                "pnl": round(t.pnl, 2),
                "hold_days": t.hold_days or "",
            }
        )
    return result
