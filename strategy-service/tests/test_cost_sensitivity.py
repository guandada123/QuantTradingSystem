"""3-5：成本敏感性矩阵（commission×slippage → 收益转负临界点）回归测试。"""

from __future__ import annotations

import pytest
from services.backtest_engine_v2.models import TradeRecord
from services.cost_sensitivity import (
    DEFAULT_STAMP_TAX,
    MIN_COMMISSION,
    cost_adjusted_total_return,
    summarize_cost_sensitivity,
)

BASE_COMMISSION = 0.00025
BASE_SLIPPAGE = 0.001


def _round_trip(
    *,
    raw_buy: float = 10.0,
    raw_sell: float = 10.2,
    qty: int = 100,
    use_dataclass: bool = False,
):
    """按引擎成本公式构造一笔 BUY→SELL 成交（price 为含基础滑点的成交价）。"""
    buy_exec = raw_buy * (1 + BASE_SLIPPAGE)
    buy_amount = buy_exec * qty
    buy_commission = max(buy_amount * BASE_COMMISSION, MIN_COMMISSION)
    sell_exec = raw_sell * (1 - BASE_SLIPPAGE)
    sell_amount = sell_exec * qty
    sell_commission = max(sell_amount * BASE_COMMISSION, MIN_COMMISSION)
    tax = sell_amount * DEFAULT_STAMP_TAX
    cash_flow = -(buy_amount + buy_commission) + (sell_amount - sell_commission - tax)
    if use_dataclass:
        trades = [
            TradeRecord(
                date="20240102",
                ts_code="000001.SZ",
                direction="BUY",
                price=buy_exec,
                quantity=qty,
                amount=buy_amount,
                slippage_cost=raw_buy * BASE_SLIPPAGE * qty,
                commission=buy_commission,
                tax=0.0,
            ),
            TradeRecord(
                date="20240110",
                ts_code="000001.SZ",
                direction="SELL",
                price=sell_exec,
                quantity=qty,
                amount=sell_amount,
                slippage_cost=raw_sell * BASE_SLIPPAGE * qty,
                commission=sell_commission,
                tax=tax,
            ),
        ]
    else:
        trades = [
            {
                "direction": "BUY",
                "price": buy_exec,
                "quantity": qty,
                "amount": buy_amount,
                "commission": buy_commission,
                "tax": 0.0,
            },
            {
                "direction": "SELL",
                "price": sell_exec,
                "quantity": qty,
                "amount": sell_amount,
                "commission": sell_commission,
                "tax": tax,
            },
        ]
    return trades, cash_flow


def test_base_cost_recomputation_matches_given_base_return():
    trades, cash_flow = _round_trip()
    initial_cash = 10000.0
    base_return = cash_flow / initial_cash
    summary = summarize_cost_sensitivity(
        trades,
        initial_cash=initial_cash,
        base_total_return=base_return,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
    )
    assert summary is not None
    assert summary["trades_analyzed"] == 2
    recomputed = cost_adjusted_total_return(
        trades,
        initial_cash=initial_cash,
        base_total_return=base_return,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
        commission_rate=BASE_COMMISSION,
        slippage=BASE_SLIPPAGE,
    )
    assert recomputed == pytest.approx(base_return, abs=1e-9)
    cells = summary["grid"]["cells"]
    base_cell = next(
        c
        for c in cells
        if c["commission_rate"] == BASE_COMMISSION and c["slippage"] == BASE_SLIPPAGE
    )
    assert base_cell["total_return"] == round(base_return, 6)


def test_matrix_monotonic_and_dataclass_trades_supported():
    trades, cash_flow = _round_trip(use_dataclass=True)
    base_return = cash_flow / 10000.0
    summary = summarize_cost_sensitivity(
        trades,
        initial_cash=10000.0,
        base_total_return=base_return,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
    )
    assert summary is not None
    matrix = summary["grid"]["matrix"]
    slippages = summary["grid"]["slippages"]
    assert len(matrix) == len(slippages) == 5
    assert all(len(row) == 5 for row in matrix)
    # 同一滑点下，佣金越高收益不增
    for row in matrix:
        assert all(row[j] >= row[j + 1] for j in range(len(row) - 1))
    # 同一佣金下，滑点越高收益不增
    for j in range(5):
        assert all(matrix[i][j] >= matrix[i + 1][j] for i in range(4))
    assert matrix[0][0] > round(base_return, 6)
    assert any(matrix[i][j] > matrix[i + 1][j] for i in range(4) for j in range(5))


def test_break_even_points_and_zero_crossing():
    trades, cash_flow = _round_trip()
    initial_cash = 10000.0
    base_return = cash_flow / initial_cash  # 约 +0.07%，成本上升后转负
    summary = summarize_cost_sensitivity(
        trades,
        initial_cash=initial_cash,
        base_total_return=base_return,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
    )
    assert summary is not None
    be = summary["break_even"]
    assert be["slippage_at_base_commission"] is not None
    assert 0.0 < be["slippage_at_base_commission"] <= 0.5
    slip_ret = cost_adjusted_total_return(
        trades,
        initial_cash=initial_cash,
        base_total_return=base_return,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
        commission_rate=BASE_COMMISSION,
        slippage=be["slippage_at_base_commission"],
    )
    assert slip_ret == pytest.approx(0.0, abs=1e-5)

    assert be["commission_at_base_slippage"] is not None
    comm_ret = cost_adjusted_total_return(
        trades,
        initial_cash=initial_cash,
        base_total_return=base_return,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
        commission_rate=be["commission_at_base_slippage"],
        slippage=BASE_SLIPPAGE,
    )
    assert comm_ret == pytest.approx(0.0, abs=1e-5)
    assert be["first_negative_cell"] is not None
    assert be["first_negative_cell"]["total_return"] < 0


def test_already_negative_base_has_no_break_even():
    trades, _ = _round_trip()
    summary = summarize_cost_sensitivity(
        trades,
        initial_cash=10000.0,
        base_total_return=-0.5,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
    )
    assert summary is not None
    be = summary["break_even"]
    assert be["slippage_at_base_commission"] is None
    assert be["commission_at_base_slippage"] is None
    first = be["first_negative_cell"]
    assert first is not None
    assert first["commission_rate"] == 0.0 and first["slippage"] == 0.0


def test_no_trades_and_invalid_initial_cash():
    summary = summarize_cost_sensitivity(
        [],
        initial_cash=10000.0,
        base_total_return=0.05,
        base_commission_rate=BASE_COMMISSION,
        base_slippage=BASE_SLIPPAGE,
    )
    assert summary is not None
    assert summary["trades_analyzed"] == 0
    assert summary["note"] == "no_executed_trades"
    assert all(v == 0.05 for row in summary["grid"]["matrix"] for v in row)
    assert summary["break_even"]["slippage_at_base_commission"] is None
    assert summary["break_even"]["commission_at_base_slippage"] is None
    assert (
        summarize_cost_sensitivity(
            [],
            initial_cash=0.0,
            base_total_return=0.1,
            base_commission_rate=BASE_COMMISSION,
            base_slippage=BASE_SLIPPAGE,
        )
        is None
    )


def test_result_persistence_stores_cost_sensitivity():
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
        "cost_sensitivity": {"trades_analyzed": 1, "grid": {"cells": []}},
    }
    record = ResultPersistence().build_db_record(
        "ma-cross", "000001.SZ", "20240101", "20240601", 100000.0, _Result(), result_dict
    )
    assert record["backtest_details"]["cost_sensitivity"] == result_dict["cost_sensitivity"]
