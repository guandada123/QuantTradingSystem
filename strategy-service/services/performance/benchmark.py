"""基准指标：基准日收益率、基准净值曲线、Beta/Alpha/Information Ratio。"""

from __future__ import annotations

import math


def calc_bench_returns(bench_nav: list[float]) -> list[float]:
    """计算基准日收益率序列

    Args:
        bench_nav: 基准净值序列

    Returns:
        基准日收益率列表
    """
    if len(bench_nav) <= 1:
        return []
    bench_returns: list[float] = []
    for i in range(1, len(bench_nav)):
        if bench_nav[i - 1] != 0:
            bench_returns.append((bench_nav[i] - bench_nav[i - 1]) / bench_nav[i - 1])
        else:
            bench_returns.append(0.0)
    return bench_returns


def calc_benchmark_nav(benchmark_data: list[dict], common_dates: list[str]) -> list[float]:
    """计算基准净值曲线

    将基准指数行情数据对齐到公共交易日列表，以初始价格归一化。

    Args:
        benchmark_data: 基准指数数据，每项含 trade_date, close 字段
        common_dates: 公共交易日列表

    Returns:
        基准净值列表（初始为1.0）
    """
    if not benchmark_data:
        return [1.0] * len(common_dates)

    bench_map = {d["trade_date"]: float(d["close"]) for d in benchmark_data}
    bench_navs: list[float] = []
    first_price = None

    for date in common_dates:
        if date in bench_map:
            if first_price is None:
                first_price = bench_map[date]
            bench_navs.append(bench_map[date] / first_price)
        else:
            bench_navs.append(bench_navs[-1] if bench_navs else 1.0)

    return bench_navs


def calc_benchmark_metrics(
    result,
    daily_returns: list[float],
    bench_returns: list[float],
    bench_nav: list[float],
    risk_free_rate: float,
    annual_return: float,
):
    """计算基准相关指标：基准收益率、Beta、Alpha、Information Ratio

    Args:
        result: 结果对象（会修改 benchmark 相关字段）
        daily_returns: 策略日收益率序列
        bench_returns: 基准日收益率序列
        bench_nav: 基准净值序列
        risk_free_rate: 无风险利率
        annual_return: 年化收益率
    """
    result.benchmark_return = (bench_nav[-1] - 1.0) if bench_nav else 0.0
    result.excess_return = result.total_return - result.benchmark_return

    min_len = min(len(daily_returns), len(bench_returns))

    if min_len > 1:
        strat_r = daily_returns[:min_len]
        bench_r = bench_returns[:min_len]
        avg_s = sum(strat_r) / min_len
        avg_b = sum(bench_r) / min_len

        # Beta = cov / var
        cov = sum((strat_r[i] - avg_s) * (bench_r[i] - avg_b) for i in range(min_len)) / min_len
        var_b = sum((bench_r[i] - avg_b) ** 2 for i in range(min_len)) / min_len
        result.beta = cov / var_b if var_b > 0 else 0.0

        # Alpha (Jensen's Alpha)
        bench_annual = (
            (bench_nav[-1] ** (252.0 / max(len(bench_nav), 1))) - 1.0 if bench_nav else 0.0
        )
        result.alpha = annual_return - (
            risk_free_rate + result.beta * (bench_annual - risk_free_rate)
        )

        # Information Ratio
        tracking_diff = [strat_r[i] - bench_r[i] for i in range(min_len)]
        avg_td = sum(tracking_diff) / min_len
        te_var = sum((td - avg_td) ** 2 for td in tracking_diff) / min_len
        tracking_error = math.sqrt(te_var) * math.sqrt(252)
        result.information_ratio = (
            (annual_return - bench_annual) / tracking_error if tracking_error > 0 else 0.0
        )
    else:
        result.beta = 0.0
        result.alpha = 0.0
        result.information_ratio = 0.0
