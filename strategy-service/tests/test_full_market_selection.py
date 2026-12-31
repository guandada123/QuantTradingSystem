"""全市场选股回归测试（2026-12-31）。

覆盖：
  1. 代码白名单：只保留沪深主板/中小板/创业板，剔除科创(688/689)、北交(4/8/92)、ETF
  2. ST / 退市名称识别
  3. combo_score 强度排序（VWM1+BBR1 > VWM1+BBR0 > VWM1+BBR-1 > VWM0+BBR1）
  4. generate_report(universe="all") 只给可执行 BUY 的前 top_n 名标 selected
  5. 模拟盘对 selected=False 的 BUY 不下单（旧报告无该字段仍按全部可买）
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from services.paper_trader import build_paper_plan

MODULE = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
spec = importlib.util.spec_from_file_location("live_pipeline_full_market", MODULE)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)

SNAPSHOT = {
    "portfolio": {"cash": 50000.0, "positions": {}},
    "watchlist": [],
    "sources": {
        "portfolio": {"status": "empty", "freshness": "fresh", "age_seconds": 5},
        "watchlist": {"status": "healthy", "freshness": "fresh", "age_seconds": 5},
    },
}


def test_full_market_code_whitelist():
    for code in ("600519.SH", "000001.SZ", "002230.SZ", "300750.SZ", "302132.SZ", "603000.SH"):
        assert live.is_full_market_stock_code(code) is True, code
    for code in (
        "688981.SH",
        "689009.SH",
        "920002.BJ",
        "830799.BJ",
        "430047.BJ",
        "588170.SH",
        "510300.SH",
        "",
    ):
        assert live.is_full_market_stock_code(code) is False, code


def test_risk_name_detects_st_and_delisting():
    for name in ("ST中珠", "*ST海越", "退市海润", "st康美"):
        assert live.is_risk_name(name) is True, name
    for name in ("贵州茅台", "科大讯飞", "", None):
        assert live.is_risk_name(name) is False, name


def test_combo_score_orders_buy_tiers():
    def score(vwm: int, bbr: int) -> float:
        return live._combo_score({"vwm": {"signal": vwm}, "bbr": {"signal": bbr}})

    assert score(1, 1) == 1.0
    assert score(1, 0) == 0.6
    assert score(1, -1) == 0.48
    assert score(0, 1) == 0.4
    assert score(1, 1) > score(1, 0) > score(1, -1) > score(0, 1)


def _buy_signal(vwm: int, bbr: int, price: float = 10.0) -> dict:
    sig = {
        "combo": {"signal": 1, "latest_buy": 0, "latest_sell": 0},
        "vwm": {"signal": vwm},
        "bbr": {"signal": bbr},
    }
    if price > 0:
        sig["realtime"] = {"current_price": price, "source_timestamp": "2026-12-31T13:10:00"}
    return sig


def test_generate_report_all_selects_top_n_executable_buys():
    # 7 只 BUY：000001..000006 可执行 + 999999 不可执行但分数最高
    plan = {
        "000001.SZ": _buy_signal(0, 1),  # 0.4
        "000002.SZ": _buy_signal(1, 0),  # 0.6
        "000003.SZ": _buy_signal(1, 1),  # 1.0
        "000004.SZ": _buy_signal(1, -1),  # 0.48
        "000005.SZ": _buy_signal(1, 0),  # 0.6（与 000002 同分，代码序）
        "000006.SZ": _buy_signal(1, -1),  # 0.48
        "000007.SZ": _buy_signal(1, 1, price=0),  # 不可执行（无行情），分数最高也不入选
    }
    stocks = [{"ts_code": code, "name": code, "source": live.FULL_MARKET_SOURCE} for code in plan]
    quotes = {
        code: ({"current_price": 10.0, "source_timestamp": "2026-12-31T13:10:00"})
        for code in plan
        if code != "000007.SZ"
    }
    report = live.generate_report(stocks, plan, SNAPSHOT, quotes=quotes, universe="all", top_n=5)

    assert report["summary"]["buy_signals"] == 7
    assert [e["ts_code"] for e in report["buy"]] == [
        "000003.SZ",  # 1.0
        "000002.SZ",  # 0.6 代码靠前
        "000005.SZ",  # 0.6
        "000004.SZ",  # 0.48
        "000006.SZ",  # 0.48
        "000001.SZ",  # 0.4
        "000007.SZ",  # 不可执行排最后
    ]
    assert report["selection"] == {
        "universe": "all",
        "top_n": 5,
        "selected": ["000003.SZ", "000002.SZ", "000005.SZ", "000004.SZ", "000006.SZ"],
    }
    selected = {e["ts_code"] for e in report["buy"] if e["selected"]}
    assert selected == set(report["selection"]["selected"])
    assert next(e for e in report["buy"] if e["ts_code"] == "000007.SZ")["selected"] is False
    assert [e["rank"] for e in report["buy"]] == [1, 2, 3, 4, 5, 6, 7]


def test_generate_report_auto_mode_has_no_selection():
    plan = {"000001.SZ": _buy_signal(1, 0)}
    stocks = [{"ts_code": "000001.SZ", "name": "000001.SZ", "source": "optimized_pool"}]
    report = live.generate_report(stocks, plan, SNAPSHOT, quotes={}, universe="auto")
    assert "selection" not in report
    assert "selected" not in report["buy"][0]


def _paper_entry(ts_code: str, *, selected: bool | None = None, price: float = 10.0) -> dict:
    entry = {
        "ts_code": ts_code,
        "name": ts_code,
        "combo_signal": "BUY",
        "combo_confidence": 1,
        "realtime": {"current_price": price, "source_timestamp": "2026-12-31T13:10:00"},
        "executable": True,
        "signal_status": "valid",
        "as_of": "2026-12-31T13:10:00",
    }
    if selected is not None:
        entry["selected"] = selected
    return entry


def test_paper_plan_skips_not_selected_buys():
    report = {
        "trade_date": "2026-12-31",
        "generated_at": "2026-12-31T13:10:05",
        "buy": [
            _paper_entry("000003.SZ", selected=True),
            _paper_entry("000001.SZ", selected=False),
        ],
        "sell": [],
    }
    plan = build_paper_plan(
        report,
        total_assets=50000.0,
        available_cash=50000.0,
        positions=[],
        orders_today=[],
        breadth=None,
        lifecycle_status=None,
    )
    assert [o["ts_code"] for o in plan["orders"]] == ["000003.SZ"]
    assert plan["orders"][0]["sizing"]["budget"] == 50000.0
    assert {"ts_code": "000001.SZ", "direction": "BUY", "reason": "not_selected"} in plan["skipped"]


def test_paper_plan_treats_missing_selected_as_buyable():
    report = {
        "trade_date": "2026-12-31",
        "generated_at": "2026-12-31T13:10:05",
        "buy": [_paper_entry("000003.SZ")],
        "sell": [],
    }
    plan = build_paper_plan(
        report,
        total_assets=50000.0,
        available_cash=50000.0,
        positions=[],
        orders_today=[],
        breadth=None,
        lifecycle_status=None,
    )
    assert [o["ts_code"] for o in plan["orders"]] == ["000003.SZ"]


def _held_pos(ts_code: str, qty: int, *, price: float = 10.0, opened: str = "2026-12-01") -> dict:
    return {
        "ts_code": ts_code,
        "total_quantity": qty,
        "available_quantity": qty,
        "opened_at": opened,
        "cost_price": price,
        "current_price": price,
        "market_value": round(price * qty, 2),
    }


def test_paper_plan_rebalance_sells_non_selected_first_then_buys_equal_split():
    # 调仓模式：持仓 000009 不在 selected → 先卖；回款 + 现金 在 2 只入选股间等分买入
    report = {
        "trade_date": "2026-12-31",
        "generated_at": "2026-12-31T13:10:05",
        "buy": [_paper_entry("000001.SZ", selected=True), _paper_entry("000002.SZ", selected=True)],
        "sell": [],
        "selection": {"universe": "all", "top_n": 5, "selected": ["000001.SZ", "000002.SZ"]},
    }
    plan = build_paper_plan(
        report,
        total_assets=12000.0,
        available_cash=2000.0,
        positions=[_held_pos("000009.SZ", 900, price=10.0)],  # 卖出回款 ≈ 9000 − 2.7 − 4.5
        orders_today=[],
        breadth=None,
        lifecycle_status=None,
    )
    directions = [o["direction"] for o in plan["orders"]]
    assert directions == ["SELL", "BUY", "BUY"]  # 卖单必须在买单之前
    sell = plan["orders"][0]
    assert (sell["ts_code"], sell["quantity"], sell["reason"]) == ("000009.SZ", 900, "rotation_out")
    # 等权目标：权益 12000 / 2 只 = 每只 6000 → 10 元价目标 600 股；
    # 回款 9000−5−4.5=8990.5，可用 2000+8990.5=10990.5 < 12013.6 → 等比缩到 0.9149 → 500 股/只
    assert plan["context"]["per_buy_budget"] == 6000.0
    buys = [o for o in plan["orders"] if o["direction"] == "BUY"]
    assert [(b["ts_code"], b["quantity"]) for b in buys] == [("000001.SZ", 500), ("000002.SZ", 500)]
    assert plan["context"]["rebalance"] is True


def test_paper_plan_rebalance_keeps_selected_holdings_and_skips_same_day_sell():
    report = {
        "trade_date": "2026-12-31",
        "buy": [_paper_entry("000001.SZ", selected=True)],
        "sell": [],
        "selection": {"universe": "all", "top_n": 5, "selected": ["000001.SZ"]},
    }
    plan = build_paper_plan(
        report,
        total_assets=5000.0,
        available_cash=5000.0,
        positions=[
            _held_pos("000001.SZ", 100, price=10.0),
            _held_pos("000009.SZ", 200, price=10.0, opened="2026-12-31"),  # 当日买入 T+1 不可卖
        ],
        orders_today=[],
        breadth=None,
        lifecycle_status=None,
    )
    codes_dirs = [(o["ts_code"], o["direction"]) for o in plan["orders"]]
    assert ("000009.SZ", "SELL") not in codes_dirs
    assert ("000001.SZ", "SELL") not in codes_dirs  # 入选持仓不卖
    reasons = {(s["ts_code"], s["direction"]): s["reason"] for s in plan["skipped"]}
    assert reasons[("000009.SZ", "SELL")] == "t1_restricted"


def test_compute_signals_exposes_indicators_snapshot():
    history = []
    for i in range(90):
        close = 10.0 + i * 0.05
        history.append(
            {
                "trade_date": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}",
                "open": close - 0.05,
                "high": close + 0.1,
                "low": close - 0.1,
                "close": close,
                "vol": 1000 + i,
                "amount": 10000.0,
            }
        )
    out = live.compute_signals("000001.SZ", history, {})
    ind = out["indicators"]
    assert set(ind) == {"rsi", "adx"}
    assert isinstance(ind["rsi"], float) and 0 <= ind["rsi"] <= 100
    assert isinstance(ind["adx"], float) and ind["adx"] >= 0


def test_generate_report_exposes_flat_adx_rsi_and_price():
    sig = _buy_signal(1, 0)
    sig["indicators"] = {"adx": 31.5, "rsi": 62.0}
    stocks = [{"ts_code": "000001.SZ", "name": "000001.SZ", "source": live.FULL_MARKET_SOURCE}]
    quotes = {"000001.SZ": {"current_price": 10.0, "source_timestamp": "2026-12-31T13:10:00"}}
    report = live.generate_report(
        stocks, {"000001.SZ": sig}, SNAPSHOT, quotes=quotes, universe="all"
    )
    entry = report["buy"][0]
    assert entry["adx"] == 31.5
    assert entry["rsi"] == 62.0
    assert entry["current_price"] == 10.0


def test_paper_plan_rebalance_trims_overweight_selected_to_equal_weight():
    report = {
        "trade_date": "2026-12-31",
        "buy": [_paper_entry("000001.SZ", selected=True), _paper_entry("000002.SZ", selected=True)],
        "sell": [],
        "selection": {"universe": "all", "top_n": 5, "selected": ["000001.SZ", "000002.SZ"]},
    }
    plan = build_paper_plan(
        report,
        total_assets=100000.0,
        available_cash=5000.0,
        positions=[
            _held_pos("000001.SZ", 8000, price=10.0)
        ],  # 等权目标 50% = 5000 股 → 超配 3000 股
        orders_today=[],
        breadth=None,
        lifecycle_status=None,
    )
    first = plan["orders"][0]
    assert (first["direction"], first["ts_code"], first["quantity"]) == ("SELL", "000001.SZ", 3000)
    assert first["reason"] == "trim_to_equal_weight"
    assert first["target_shares"] == 5000 and first["held_shares"] == 8000
    buys = [o for o in plan["orders"] if o["direction"] == "BUY"]
    assert buys and buys[0]["ts_code"] == "000002.SZ"
    assert 0 < buys[0]["quantity"] <= 5000  # 受可用资金等比缩放
