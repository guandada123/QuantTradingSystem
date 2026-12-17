"""PerformanceCalculator 基准 mixin：基准净值、基准收益与基准对比指标。"""

import math

from .contracts import _PerformanceCalculatorContract


class _BenchmarkMixin(_PerformanceCalculatorContract):
    """基准净值与基准对比指标"""

    def calc_benchmark_nav(
        self, benchmark_data: list[dict], common_dates: list[str]
    ) -> list[float]:
        """计算基准净值曲线

        Args:
            benchmark_data: 基准指数数据列表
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

    @staticmethod
    def calc_bench_returns(bench_nav: list[float]) -> list[float]:
        """计算基准日收益率序列"""
        if len(bench_nav) <= 1:
            return []
        bench_returns: list[float] = []
        for i in range(1, len(bench_nav)):
            if bench_nav[i - 1] != 0:
                bench_returns.append((bench_nav[i] - bench_nav[i - 1]) / bench_nav[i - 1])
            else:
                bench_returns.append(0.0)
        return bench_returns

    def calc_benchmark_metrics(
        self,
        result,
        daily_returns: list[float],
        bench_returns: list[float],
        bench_nav: list[float],
        risk_free_rate: float,
    ):
        """计算基准相关指标：基准收益率、Beta、Alpha、Information Ratio

        Args:
            result: BacktestResult 实例（原地修改）
            daily_returns: 策略日收益率序列
            bench_returns: 基准日收益率序列
            bench_nav: 基准净值序列
            risk_free_rate: 无风险利率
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

            # 2026-12-17 修复：基准缺失时 bench_nav 为 [1.0] * n（engine 无基准时的填充），
            # vary_b == 0 表面看是"零波动基准"，但 alpha/IR 仍会算出
            # annual_return - rf 与 annual_return / 0 类数值 —— 输出"无基准的 alpha"
            # 属虚假指标。基准无波动（var_b == 0）时 beta/alpha/IR 一律 0。
            if var_b > 0:
                # Alpha (Jensen's Alpha)
                bench_annual = (bench_nav[-1] ** (252.0 / max(len(bench_nav), 1))) - 1.0
                result.alpha = result.annual_return - (
                    risk_free_rate + result.beta * (bench_annual - risk_free_rate)
                )

                # Information Ratio
                tracking_diff = [strat_r[i] - bench_r[i] for i in range(min_len)]
                avg_td = sum(tracking_diff) / min_len
                te_var = sum((td - avg_td) ** 2 for td in tracking_diff) / min_len
                tracking_error = math.sqrt(te_var) * math.sqrt(252)
                result.information_ratio = (
                    (result.annual_return - bench_annual) / tracking_error
                    if tracking_error > 0
                    else 0.0
                )
            else:
                result.alpha = 0.0
                result.information_ratio = 0.0
        else:
            result.beta = 0.0
            result.alpha = 0.0
            result.information_ratio = 0.0
