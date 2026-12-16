"""风险指标：最大回撤、波动率、夏普、Calmar、Sortino。"""

from __future__ import annotations

import math


def calc_max_drawdown(navs: list[float]) -> float:
    """计算最大回撤

    Args:
        navs: 净值序列

    Returns:
        最大回撤比率（0~1 之间）
    """
    peak = 0.0
    max_dd = 0.0
    for nav in navs:
        peak = max(peak, nav)
        dd = (peak - nav) / peak if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
    return max_dd


def calc_risk_metrics(
    result,
    daily_returns: list[float],
    risk_free_rate: float,
    annual_return: float,
    navs: list[float],
):
    """计算波动率、夏普、最大回撤、Calmar、Sortino 等风险指标

    Args:
        result: 结果对象（会修改 risk_free_rate 之外的字段）
        daily_returns: 日收益率序列
        risk_free_rate: 无风险利率（年化）
        annual_return: 年化收益率
        navs: 净值序列
    """
    # 年化波动率
    if daily_returns:
        avg_ret = sum(daily_returns) / len(daily_returns)
        variance = sum((r - avg_ret) ** 2 for r in daily_returns) / len(daily_returns)
        result.volatility = math.sqrt(variance) * math.sqrt(252)
    else:
        result.volatility = 0.0

    # 夏普比率
    result.sharpe_ratio = (
        (annual_return - risk_free_rate) / result.volatility if result.volatility > 0 else 0.0
    )

    # 最大回撤
    result.max_drawdown = calc_max_drawdown(navs)

    # Calmar Ratio
    result.calmar_ratio = annual_return / result.max_drawdown if result.max_drawdown > 0 else 0.0

    # Sortino Ratio
    downside_returns = [r for r in daily_returns if r < 0]
    if downside_returns:
        downside_var = sum(r**2 for r in downside_returns) / len(daily_returns)
        downside_vol = math.sqrt(downside_var) * math.sqrt(252)
        result.sortino_ratio = (
            (annual_return - risk_free_rate) / downside_vol if downside_vol > 0 else 0.0
        )
    else:
        result.sortino_ratio = 0.0
