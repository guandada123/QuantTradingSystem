"""PerformanceCalculator 收益 mixin：总收益/年化收益与日收益率序列。"""

from .contracts import _PerformanceCalculatorContract


class _ReturnsMixin(_PerformanceCalculatorContract):
    """收益指标与日收益率序列"""

    def calc_return_metrics(self, result, final_nav: float, trading_days: int):
        """计算总收益率和年化收益率

        Args:
            result: BacktestResult 实例（原地修改）
            final_nav: 最终净值
            trading_days: 交易日数
        """
        result.total_return = final_nav - 1.0
        result.annual_return = (
            (final_nav ** (252.0 / trading_days)) - 1.0 if trading_days > 0 else 0.0
        )

    @staticmethod
    def calc_daily_returns(navs: list[float]) -> list[float]:
        """计算日收益率序列"""
        daily_returns: list[float] = []
        for i in range(1, len(navs)):
            if navs[i - 1] != 0:
                daily_returns.append((navs[i] - navs[i - 1]) / navs[i - 1])
            else:
                daily_returns.append(0.0)
        return daily_returns
