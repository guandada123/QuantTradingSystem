"""PerformanceCalculator 交易 mixin：交易统计与月度收益聚合。"""

from .contracts import _PerformanceCalculatorContract


class _TradesMixin(_PerformanceCalculatorContract):
    """交易统计与月度收益聚合"""

    def calc_trade_metrics(
        self,
        result,
        trades: list,
        daily_values: list[dict],
        total_trade_amount: float,
    ):
        """计算交易统计指标（胜率、盈亏比、换手率等）

        Args:
            result: BacktestResult 实例（原地修改）
            trades: 交易记录列表
            daily_values: 每日净值列表
            total_trade_amount: 总成交金额
        """
        sell_trades = [t for t in trades if t.direction == "SELL"]
        result.total_trades = len(sell_trades)
        result.winning_trades = sum(1 for t in sell_trades if t.pnl > 0)
        result.losing_trades = sum(1 for t in sell_trades if t.pnl <= 0)
        result.win_rate = (
            result.winning_trades / result.total_trades if result.total_trades > 0 else 0.0
        )

        # 盈亏比 Profit Factor
        total_profit = sum(t.pnl for t in sell_trades if t.pnl > 0)
        total_loss = abs(sum(t.pnl for t in sell_trades if t.pnl < 0))
        result.profit_factor = total_profit / total_loss if total_loss > 0 else 0.0

        # 平均持仓天数
        if sell_trades:
            result.avg_hold_days = sum(t.hold_days for t in sell_trades) / len(sell_trades)

        # 换手率
        avg_value = (
            sum(dv["value"] for dv in daily_values) / len(daily_values) if daily_values else 1.0
        )
        result.turnover_rate = total_trade_amount / avg_value if avg_value > 0 else 0.0

    @staticmethod
    def calc_monthly_returns(equity_curve: list[dict]) -> list[dict]:
        """计算每月收益率

        将净值曲线按月聚合，计算每个自然月的收益率。

        Args:
            equity_curve: 每日净值列表 [{date, nav, ...}]

        Returns:
            月度收益列表 [{year, month, return}, ...]
        """
        if not equity_curve:
            return []

        monthly: dict[tuple[int, int], list[float]] = {}
        for dv in equity_curve:
            date_str = dv["date"]
            try:
                if len(date_str) == 8:  # YYYYMMDD
                    year = int(date_str[:4])
                    month = int(date_str[4:6])
                else:  # YYYY-MM-DD
                    parts = date_str.split("-")
                    year = int(parts[0])
                    month = int(parts[1])
            except (ValueError, IndexError):
                continue

            key = (year, month)
            nav = dv["nav"]
            if key not in monthly:
                monthly[key] = [nav, nav]
            else:
                monthly[key][1] = nav

        results: list[dict] = []
        sorted_keys = sorted(monthly.keys())
        prev_nav = 1.0
        for key in sorted_keys:
            first_nav, last_nav = monthly[key]
            # 月度收益 = 月末净值 / 上月末净值 - 1
            month_ret = (last_nav / prev_nav) - 1.0 if prev_nav > 0 else 0.0
            results.append({"year": key[0], "month": key[1], "return": round(month_ret, 6)})
            prev_nav = last_nav

        return results
