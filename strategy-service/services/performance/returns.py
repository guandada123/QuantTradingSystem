"""收益指标：日收益率序列、总收益率与年化收益率。"""

from __future__ import annotations


def calc_daily_returns(navs: list[float]) -> list[float]:
    """计算日收益率序列

    Args:
        navs: 净值序列

    Returns:
        日收益率列表（比净值短1个元素）
    """
    daily_returns: list[float] = []
    for i in range(1, len(navs)):
        if navs[i - 1] != 0:
            daily_returns.append((navs[i] - navs[i - 1]) / navs[i - 1])
        else:
            daily_returns.append(0.0)
    return daily_returns


def calc_return_metrics(
    result,
    final_nav: float,
    trading_days: int,
):
    """计算总收益率和年化收益率"""
    result.total_return = final_nav - 1.0
    if trading_days > 0:
        result.annual_return = (final_nav ** (252.0 / trading_days)) - 1.0
    else:
        result.annual_return = 0.0
