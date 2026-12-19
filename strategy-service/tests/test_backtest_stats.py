"""3-4：Monte Carlo + bootstrap 95%CI 统计模块测试。"""

from __future__ import annotations

from services.backtest_stats import (
    bootstrap_trade_stats,
    extract_realized_pnls,
    monte_carlo_trade_paths,
    summarize_trade_statistics,
)


def test_n_less_than_2_returns_none():
    assert bootstrap_trade_stats([]) is None
    assert bootstrap_trade_stats([5.0]) is None
    assert monte_carlo_trade_paths([]) is None
    assert monte_carlo_trade_paths([5.0]) is None
    summary = summarize_trade_statistics([{"direction": "SELL", "pnl": 5.0}])
    assert summary["trades_analyzed"] == 1
    assert summary["bootstrap"] is None
    assert summary["monte_carlo"] is None


def test_bootstrap_point_and_ci_bounds():
    pnls = [10.0, -5.0, 3.0, -2.0, 7.0]
    stats = bootstrap_trade_stats(pnls, n_resamples=500, seed=7)
    assert stats is not None
    assert stats["n_trades"] == 5
    assert stats["n_resamples"] == 500
    assert stats["seed"] == 7
    exp = stats["expectancy"]
    assert exp["point"] == 2.6
    assert exp["ci95"][0] <= exp["ci95"][1]
    win = stats["win_rate"]
    assert win["point"] == 0.6
    assert 0.0 <= win["ci95"][0] <= win["ci95"][1] <= 1.0


def test_bootstrap_is_reproducible_with_fixed_seed():
    pnls = [4.0, -1.0, 2.5, 6.0, -3.0, 0.5]
    a = bootstrap_trade_stats(pnls, n_resamples=300, seed=42)
    b = bootstrap_trade_stats(pnls, n_resamples=300, seed=42)
    c = bootstrap_trade_stats(pnls, n_resamples=300, seed=43)
    assert a == b
    assert a != c
    mc_a = monte_carlo_trade_paths(pnls, n_simulations=300, seed=42)
    mc_b = monte_carlo_trade_paths(pnls, n_simulations=300, seed=42)
    mc_c = monte_carlo_trade_paths(pnls, n_simulations=300, seed=43)
    assert mc_a == mc_b
    assert mc_a != mc_c


def test_all_winning_trades_have_certain_win_rate_and_zero_loss_probability():
    pnls = [1.0, 2.0, 3.0, 4.0]
    stats = bootstrap_trade_stats(pnls, n_resamples=200, seed=1)
    assert stats is not None
    assert stats["win_rate"]["ci95"] == [1.0, 1.0]
    mc = monte_carlo_trade_paths(pnls, n_simulations=200, seed=1)
    assert mc is not None
    assert mc["prob_loss"] == 0.0
    assert mc["max_drawdown_pnl"]["ci95"] == [0.0, 0.0]
    # 有放回抽样下累计盈亏有分布，但期望约为原始总盈亏 1+2+3+4=10，且区间两端都为正
    assert mc["total_pnl"]["ci95"][0] > 0.0
    assert mc["total_pnl"]["ci95"][0] < mc["total_pnl"]["ci95"][1]
    assert abs(mc["total_pnl"]["mean"] - 10.0) < 0.5


def test_monte_carlo_bounds_and_loss_probability():
    pnls = [10.0, -8.0, 5.0, -6.0]
    mc = monte_carlo_trade_paths(pnls, n_simulations=400, seed=42)
    assert mc is not None
    assert 0.0 < mc["prob_loss"] <= 1.0
    total = mc["total_pnl"]
    assert total["ci95"][0] <= total["mean"] <= total["ci95"][1]
    dd = mc["max_drawdown_pnl"]
    assert dd["ci95"][0] >= 0.0
    assert dd["ci95"][0] <= dd["ci95"][1]


def test_extract_realized_pnls_only_sell_trades():
    class _Trade:
        def __init__(self, direction: str, pnl: float):
            self.direction = direction
            self.pnl = pnl

    trades = [
        _Trade("BUY", 0.0),
        _Trade("SELL", 12.5),
        {"direction": "卖出", "pnl": -3.0},
        {"direction": "买入", "pnl": 99.0},
        {"direction": "SELL", "pnl": "4.5"},
    ]
    assert extract_realized_pnls(trades) == [12.5, -3.0, 4.5]


def test_summarize_contains_disclaimer_and_both_sections():
    trades = [
        {"direction": "SELL", "pnl": 5.0},
        {"direction": "SELL", "pnl": -2.0},
        {"direction": "SELL", "pnl": 3.0},
    ]
    summary = summarize_trade_statistics(trades, n_resamples=100, n_simulations=100, seed=42)
    assert summary["trades_analyzed"] == 3
    assert "不是盈利承诺" in summary["disclaimer"]
    assert summary["bootstrap"]["n_trades"] == 3
    assert summary["monte_carlo"]["n_trades"] == 3


def test_result_persistence_stores_statistics_in_backtest_details():
    from services.result_persistence import ResultPersistence

    class _Result:
        equity_curve = []
        winning_trades = 1
        losing_trades = 0
        avg_hold_days = 2.0

    result_dict = {
        "metrics": {
            "total_return": 0.1,
            "annual_return": 0.2,
            "sharpe_ratio": 1.0,
            "max_drawdown": 0.05,
            "win_rate": 1.0,
            "profit_loss_ratio": 2.0,
            "total_trades": 1,
        },
        "equity_curve": [],
        "benchmark_curve": [],
        "drawdown_curve": [],
        "monthly_returns": [],
        "trades": [],
        "statistics": {"trades_analyzed": 1, "bootstrap": None, "monte_carlo": None},
    }
    record = ResultPersistence().build_db_record(
        "ma-cross", "000001.SZ", "20240101", "20240601", 100000.0, _Result(), result_dict
    )
    assert record["backtest_details"]["statistics"] == result_dict["statistics"]
