"""交易统计指标：胜率、盈亏比、平均持仓、换手率。"""

from __future__ import annotations


def calc_trade_metrics(
    result,
    trades: list,
    daily_values: list[dict],
    total_trade_amount: float,
):
    """计算交易统计指标

    Args:
        result: 结果对象（会修改交易相关字段）
        trades: 交易记录列表
        daily_values: 每日净值数据列表
        total_trade_amount: 总交易金额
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
    avg_value = sum(dv["value"] for dv in daily_values) / len(daily_values) if daily_values else 1.0
    result.turnover_rate = total_trade_amount / avg_value if avg_value > 0 else 0.0
