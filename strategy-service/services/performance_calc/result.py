"""PerformanceCalculator 结果 mixin：build_result 指标装配。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .contracts import _PerformanceCalculatorContract

if TYPE_CHECKING:
    from ..backtest_engine_v2 import BacktestResult


class _ResultMixin(_PerformanceCalculatorContract):
    """指标装配"""

    def build_result(
        self,
        trades: list,
        daily_values: list[dict],
        total_trade_amount: float,
        config,
    ) -> BacktestResult:
        """构建回测结果并计算所有绩效指标

        Args:
            trades: 引擎的交易记录列表
            daily_values: 引擎的每日净值列表
            total_trade_amount: 引擎的总成交金额
            config: BacktestConfig 实例

        Returns:
            BacktestResult 实例
        """
        # Late import to avoid circular dependency
        from ..backtest_engine_v2 import BacktestResult

        result = BacktestResult()
        result.trades = trades
        result.equity_curve = daily_values

        if not daily_values:
            return result

        navs = [dv["nav"] for dv in daily_values]
        final_nav = navs[-1] if navs else 1.0
        trading_days = len(navs)

        # 收益指标
        self.calc_return_metrics(result, final_nav, trading_days)

        # 日收益率序列（供后续风险指标复用）
        daily_returns = self.calc_daily_returns(navs)

        # 风险指标
        self.calc_risk_metrics(result, daily_returns, config.risk_free_rate)

        # 基准相关指标
        bench_returns = self.calc_bench_returns(
            [dv.get("benchmark_nav", 1.0) for dv in daily_values]
        )
        bench_nav = [dv.get("benchmark_nav", 1.0) for dv in daily_values]
        self.calc_benchmark_metrics(
            result, daily_returns, bench_returns, bench_nav, config.risk_free_rate
        )

        # 交易统计
        self.calc_trade_metrics(result, trades, daily_values, total_trade_amount)

        # 月度收益
        result.monthly_returns = self.calc_monthly_returns(daily_values)

        return result
