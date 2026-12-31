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
