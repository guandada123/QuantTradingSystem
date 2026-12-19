"""3-6：独立账本 Decimal 重算对账回归测试（含反例：改坏手续费/印花税/滑点/盈亏可被发现）。"""

from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest
from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine
from services.ledger_reconcile import reconcile_trades

COMMISSION_RATE = 0.00025
STAMP_TAX = 0.001
SLIPPAGE = 0.001
INITIAL_CASH = 100000.0


def _round_trip(
    *,
    raw_buy: float = 10.0,
    raw_sell: float = 10.5,
    qty: int = 1000,
    commission_rate: float = COMMISSION_RATE,
    slippage: float = SLIPPAGE,
):
    buy_exec = raw_buy * (1 + slippage)
    buy_amount = buy_exec * qty
    buy_commission = max(buy_amount * commission_rate, 5.0)
    sell_exec = raw_sell * (1 - slippage)
    sell_amount = sell_exec * qty
    sell_commission = max(sell_amount * commission_rate, 5.0)
    tax = sell_amount * STAMP_TAX
    pnl = (sell_amount - sell_commission - tax) - (buy_amount + buy_commission)
    trades = [
        {
            "date": "20240102",
            "ts_code": "000001.SZ",
            "direction": "BUY",
            "price": buy_exec,
            "quantity": qty,
            "amount": buy_amount,
            "slippage_cost": raw_buy * slippage * qty,
            "commission": buy_commission,
            "tax": 0.0,
            "pnl": 0.0,
        },
        {
            "date": "20240110",
            "ts_code": "000001.SZ",
            "direction": "SELL",
            "price": sell_exec,
            "quantity": qty,
            "amount": sell_amount,
            "slippage_cost": raw_sell * slippage * qty,
            "commission": sell_commission,
            "tax": tax,
            "pnl": pnl,
        },
    ]
    return trades, pnl


def _reconcile(trades, **kwargs):
    params = {
        "initial_cash": INITIAL_CASH,
        "commission_rate": COMMISSION_RATE,
        "stamp_tax": STAMP_TAX,
        "slippage": SLIPPAGE,
    }
    params.update(kwargs)
    return reconcile_trades(trades, **params)


def test_clean_round_trip_reconciles_ok():
    trades, pnl = _round_trip()
    result = _reconcile(trades, expected_final_cash=INITIAL_CASH + pnl)
    assert result["ok"] is True
    assert result["mismatch_count"] == 0
    assert result["trades_checked"] == 2
    assert result["residual_positions"] == {}
    assert all(result["checks"].values())
    assert result["ledger_final_cash"] == round(INITIAL_CASH + pnl, 2)
    assert result["ledger_realized_pnl"] == round(pnl, 2)


def test_wrong_commission_rate_is_detected():
    # 模拟「手续费被改坏」：记录里的佣金按 4 倍费率算（且 pnl 也按错佣金记账）
    trades, _ = _round_trip(qty=1000)
    bad = copy.deepcopy(trades)
    for t in bad:
        if t["direction"] == "BUY":
            t["commission"] = round(t["amount"] * 0.001, 4)
    result = _reconcile(bad)
    assert result["ok"] is False
    fields = {m["field"] for m in result["mismatches"]}
    assert "commission" in fields
    comm_mismatch = next(m for m in result["mismatches"] if m["field"] == "commission")
    assert comm_mismatch["recomputed"] == 5.0
    assert comm_mismatch["recorded"] > comm_mismatch["recomputed"]


def test_tax_slippage_amount_pnl_tampering_detected():
    trades, pnl = _round_trip(qty=2000)
    # 1) 卖出漏印花税
    bad_tax = copy.deepcopy(trades)
    bad_tax[1]["tax"] = 0.0
    assert "tax" in {m["field"] for m in _reconcile(bad_tax)["mismatches"]}

    # 2) 滑点成本被清零
    bad_slip = copy.deepcopy(trades)
    bad_slip[0]["slippage_cost"] = 0.0
    assert "slippage_cost" in {m["field"] for m in _reconcile(bad_slip)["mismatches"]}

    # 3) 成交额被改坏
    bad_amount = copy.deepcopy(trades)
    bad_amount[0]["amount"] *= 1.1
    assert "amount" in {m["field"] for m in _reconcile(bad_amount)["mismatches"]}

    # 4) 回合盈亏漏扣买入佣金
    bad_pnl = copy.deepcopy(trades)
    bad_pnl[1]["pnl"] = pnl + 5.0
    assert "pnl" in {m["field"] for m in _reconcile(bad_pnl)["mismatches"]}


def test_final_cash_mismatch_is_detected():
    trades, pnl = _round_trip()
    result = _reconcile(trades, expected_final_cash=INITIAL_CASH + pnl + 12.34)
    assert result["ok"] is False
    assert result["checks"]["final_cash"] is False
    assert any(m["field"] == "final_cash" for m in result["mismatches"])


def test_oversell_and_unknown_direction_detected():
    _, _ = _round_trip()
    sell_only = copy.deepcopy(_round_trip()[0][1:])
    result = _reconcile(sell_only)
    assert result["ok"] is False
    assert result["checks"]["position"] is False

    unknown = copy.deepcopy(_round_trip()[0])
    unknown[0]["direction"] = "HOLD"
    result2 = _reconcile(unknown)
    assert result2["ok"] is False
    assert result2["checks"]["direction"] is False


def test_tolerance_allows_float_noise_but_flags_real_diff():
    trades, _ = _round_trip()
    noisy = copy.deepcopy(trades)
    noisy[0]["commission"] += 0.005
    assert _reconcile(noisy)["ok"] is True
    bad = copy.deepcopy(trades)
    bad[0]["commission"] += 0.02
    assert _reconcile(bad)["ok"] is False


def _trading_days(n: int, start: date = date(2024, 3, 1)) -> list[str]:
    out: list[str] = []
    day = start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.strftime("%Y%m%d"))
        day += timedelta(days=1)
    return out


def test_engine_run_self_check_passes_on_real_trades():
    bars = [
        {
            "trade_date": d,
            "open": 100.0,
            "close": 100.0,
            "high": 100.5,
            "low": 99.5,
            "vol": 1_000_000,
        }
        for d in _trading_days(24)
    ]
    cfg = BacktestConfig(
        ts_codes=["000001.SZ"],
        strategies=["ma-cross"],
        start_date="20240301",
        end_date="20240430",
        initial_cash=INITIAL_CASH,
        commission_rate=COMMISSION_RATE,
        stamp_tax=STAMP_TAX,
        slippage=SLIPPAGE,
    )
    engine = EnhancedBacktestEngine(cfg)
    signals = [0] * len(bars)
    signals[5] = 1  # idx6 开盘买入
    signals[10] = -1  # idx11 开盘卖出
    engine.generate_signals = lambda df_data, strategy, params=None: list(signals)
    result = engine.run(data={"000001.SZ": bars}, benchmark_data=[])
    assert result.trades, "合成数据应至少产生一笔可执行回合"
    rec = result.ledger_reconciliation
    assert rec["ok"] is True, rec
    assert rec["trades_checked"] == len(result.trades)
    assert rec["residual_positions"] == {}
    assert rec["ledger_final_cash"] == pytest.approx(engine.cash, abs=0.02)


def test_result_persistence_stores_ledger_reconciliation():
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
        "ledger_reconciliation": {"ok": True, "mismatch_count": 0},
    }
    record = ResultPersistence().build_db_record(
        "ma-cross", "000001.SZ", "20240101", "20240601", 100000.0, _Result(), result_dict
    )
    assert (
        record["backtest_details"]["ledger_reconciliation"] == result_dict["ledger_reconciliation"]
    )
