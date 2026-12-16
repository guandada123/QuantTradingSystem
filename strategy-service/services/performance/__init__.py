"""
绩效指标计算模块（门面）
独立纯函数集合，用于计算回测绩效指标。
支持：收益率、风险指标（波动率/夏普/最大回撤/索提诺/Calmar）、
基准对比（Beta/Alpla/Information Ratio）、交易统计、月度收益。

实现拆分至：
- returns.py：calc_daily_returns / calc_return_metrics
- risk.py：calc_max_drawdown / calc_risk_metrics
- benchmark.py：calc_bench_returns / calc_benchmark_nav / calc_benchmark_metrics
- trades.py：calc_trade_metrics
- monthly.py：calc_monthly_returns

外部导入路径 ``services.performance.{calc_daily_returns, ..., calc_monthly_returns}`` 保持不变。
"""

from __future__ import annotations

from .benchmark import calc_bench_returns, calc_benchmark_metrics, calc_benchmark_nav
from .monthly import calc_monthly_returns
from .returns import calc_daily_returns, calc_return_metrics
from .risk import calc_max_drawdown, calc_risk_metrics
from .trades import calc_trade_metrics

__all__ = [
    "calc_bench_returns",
    "calc_benchmark_metrics",
    "calc_benchmark_nav",
    "calc_daily_returns",
    "calc_max_drawdown",
    "calc_monthly_returns",
    "calc_return_metrics",
    "calc_risk_metrics",
    "calc_trade_metrics",
]
