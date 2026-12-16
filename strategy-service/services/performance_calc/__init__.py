"""
绩效分析模块（门面）
计算回测结果的各项绩效指标，包括收益、风险、基准对比、交易统计和月度聚合。
由 EnhancedBacktestEngine 委托调用。

职责范围：
- 基准净值曲线计算
- 收益指标（总收益、年化收益）
- 风险指标（波动率、夏普、最大回撤、Calmar、Sortino）
- 基准对比指标（Beta、Alpha、Information Ratio）
- 交易统计（胜率、盈亏比、平均持仓、换手率）
- 月度收益聚合

实现拆分至：
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- base.py：_BaseMixin（__init__ 配置持有）
- returns.py：_ReturnsMixin（calc_return_metrics / calc_daily_returns）
- risk.py：_RiskMixin（calc_risk_metrics / calc_max_drawdown）
- benchmark.py：_BenchmarkMixin（calc_benchmark_nav / calc_bench_returns / calc_benchmark_metrics）
- trades.py：_TradesMixin（calc_trade_metrics / calc_monthly_returns）
- result.py：_ResultMixin（build_result）

外部导入路径 ``services.performance_calc.PerformanceCalculator`` 保持不变。
"""

import logging

from .base import _BaseMixin
from .benchmark import _BenchmarkMixin
from .result import _ResultMixin
from .returns import _ReturnsMixin
from .risk import _RiskMixin
from .trades import _TradesMixin

logger = logging.getLogger(__name__)

__all__ = ["PerformanceCalculator", "logger"]


class PerformanceCalculator(
    _BaseMixin,
    _ReturnsMixin,
    _RiskMixin,
    _BenchmarkMixin,
    _TradesMixin,
    _ResultMixin,
):
    """绩效分析器

    封装回测绩效指标计算逻辑，由 EnhancedBacktestEngine 创建并委托调用。
    纯计算逻辑，不持有引擎状态（除 config 外）。
    """
