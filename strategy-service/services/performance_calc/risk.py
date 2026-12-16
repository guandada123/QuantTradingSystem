"""PerformanceCalculator 风险 mixin：波动率/夏普/最大回撤等风险指标。"""

import math

from .contracts import _PerformanceCalculatorContract


class _RiskMixin(_PerformanceCalculatorContract):
    """风险指标"""

    def calc_risk_metrics(self, result, daily_returns: list[float], risk_free_rate: float):
        """计算波动率、夏普、最大回撤、Calmar、Sortino 等风险指标

        Args:
            result: BacktestResult 实例（原地修改）
            daily_returns: 日收益率序列
            risk_free_rate: 无风险利率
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
            (result.annual_return - risk_free_rate) / result.volatility
            if result.volatility > 0
            else 0.0
        )

        # 最大回撤（由调用方传入 equity_curve 自行计算或由本类辅助方法处理）
        # 注意：此处使用 result 中已补充 equity_curve 的 nav 序列
        # 实际回撤由 build_result → 引擎 _enrich_equity_curve 填充后计算
        result.max_drawdown = self.calc_max_drawdown([dv["nav"] for dv in result.equity_curve])

        # Calmar Ratio
        result.calmar_ratio = (
            result.annual_return / result.max_drawdown if result.max_drawdown > 0 else 0.0
        )

        # Sortino Ratio
        downside_returns = [r for r in daily_returns if r < 0]
        if downside_returns:
            downside_var = sum(r**2 for r in downside_returns) / len(daily_returns)
            downside_vol = math.sqrt(downside_var) * math.sqrt(252)
            result.sortino_ratio = (
                (result.annual_return - risk_free_rate) / downside_vol if downside_vol > 0 else 0.0
            )
        else:
            result.sortino_ratio = 0.0

    @staticmethod
    def calc_max_drawdown(navs: list[float]) -> float:
        """计算最大回撤

        Args:
            navs: 净值序列

        Returns:
            最大回撤（0~1 之间）
        """
        peak = 0.0
        max_dd = 0.0
        for nav in navs:
            peak = max(peak, nav)
            dd = (peak - nav) / peak if peak > 0 else 0.0
            max_dd = max(max_dd, dd)
        return max_dd
