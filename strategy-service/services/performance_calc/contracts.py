"""PerformanceCalculator 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``PerformanceCalculator`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""


class _PerformanceCalculatorContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 PerformanceCalculator 覆盖）"""

    # 由 _BaseMixin.__init__ 赋值
    config: object

    def calc_benchmark_nav(
        self, benchmark_data: list[dict], common_dates: list[str]
    ) -> list[float]:
        raise NotImplementedError

    def calc_return_metrics(self, result, final_nav: float, trading_days: int):
        raise NotImplementedError

    @staticmethod
    def calc_daily_returns(navs: list[float]) -> list[float]:
        raise NotImplementedError

    def calc_risk_metrics(self, result, daily_returns: list[float], risk_free_rate: float):
        raise NotImplementedError

    @staticmethod
    def calc_max_drawdown(navs: list[float]) -> float:
        raise NotImplementedError

    @staticmethod
    def calc_bench_returns(bench_nav: list[float]) -> list[float]:
        raise NotImplementedError

    def calc_benchmark_metrics(
        self,
        result,
        daily_returns: list[float],
        bench_returns: list[float],
        bench_nav: list[float],
        risk_free_rate: float,
    ):
        raise NotImplementedError

    def calc_trade_metrics(
        self, result, trades: list, daily_values: list[dict], total_trade_amount: float
    ):
        raise NotImplementedError

    @staticmethod
    def calc_monthly_returns(equity_curve: list[dict]) -> list[dict]:
        raise NotImplementedError
