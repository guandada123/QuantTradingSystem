"""模拟盘纸面成交（services.paper_trader，2026-12-20 用户授权）测试。"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from services import paper_trader
from services.paper_trader import (
    PAPER_ACCOUNT_ID,
    build_paper_plan,
    compute_atr_value,
    is_paper_trading_enabled,
    run_paper_trading,
    size_buy_order,
)
from sqlalchemy import create_engine, text

MAIN_RALLY_BREADTH = {
    "advance_count": 3000,
    "decline_count": 1000,
    "limit_up_count": 80,
    "limit_down_count": 5,
    "broken_board_count": 10,
}
FREEZE_BREADTH = {
    "advance_count": 1000,
    "decline_count": 3000,
    "limit_up_count": 20,
    "limit_down_count": 25,
    "broken_board_count": 30,
}


def _bars(n: int = 30, base: float = 10.0) -> list[dict]:
    bars = []
    for i in range(n):
        close = base + i * 0.1
        bars.append(
            {
                "trade_date": f"2026-01-{i + 1:02d}",
                "open": close,
                "high": close + 0.5,
                "low": close - 0.5,
                "close": close,
                "vol": 1000,
                "amount": 10000.0,
            }
        )
    return bars


def _entry(
    ts_code: str = "002338.SZ",
    *,
    executable: bool = True,
    price: float = 20.0,
    signal: str = "BUY",
) -> dict:
    return {
        "ts_code": ts_code,
        "name": "测试股",
        "source": "optimized_pool",
        "combo_signal": signal,
        "combo_confidence": 1,
        "realtime": {"current_price": price, "source_timestamp": "2026-12-21T09:42:00"},
        "signal_status": "valid" if executable else "invalid",
        "executable": executable,
        "as_of": "2026-12-21T09:42:00",
    }


def _report(buy: list | None = None, sell: list | None = None, trade_date: str = "2026-12-21"):
    return {
        "trade_date": trade_date,
        "generated_at": f"{trade_date}T09:42:00",
        "buy": buy if buy is not None else [],
        "sell": sell if sell is not None else [],
    }


def _plan(report, **overrides):
    kwargs = {
        "total_assets": 51134.0,
        "available_cash": 51134.0,
        "positions": [],
        "orders_today": [],
        "histories": {"002338.SZ": _bars(), "000001.SZ": _bars()},
        "breadth": MAIN_RALLY_BREADTH,
        "lifecycle_status": "probation",
    }
    kwargs.update(overrides)
    return build_paper_plan(report, **kwargs)


def _sqlite_engine(*, with_account: bool = True, with_breadth: bool = True):
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE accounts (account_id TEXT PRIMARY KEY, total_assets REAL, "
                "available_cash REAL)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE positions (account_id TEXT, ts_code TEXT, total_quantity INTEGER, "
                "available_quantity INTEGER, opened_at TIMESTAMP)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE orders (account_id TEXT, ts_code TEXT, direction TEXT, "
                "created_at TIMESTAMP)"
            )
        )
        conn.execute(
            text("CREATE TABLE daily_quote (ts_code TEXT, trade_date DATE, close REAL, high REAL)")
        )
        conn.execute(
            text(
                "CREATE TABLE signal_outcomes (strategy_name TEXT, adjusted_return REAL, "
                "is_win BOOLEAN)"
            )
        )
        if with_account:
            conn.execute(
                text(
                    "INSERT INTO accounts VALUES ('SIM_001', 51134.0, 51134.0), "
                    "('REAL_001', 40868.98, 9687.98)"
                )
            )
        if with_breadth:
            prev = datetime(2026, 12, 17).date()
            cur = datetime(2026, 12, 18).date()
            rows = [
                ("000001.SZ", prev, 10.0, 10.2),
                ("000001.SZ", cur, 10.3, 10.4),
                ("000002.SZ", prev, 10.0, 10.2),
                ("000002.SZ", cur, 10.2, 10.3),
                ("000003.SZ", prev, 10.0, 10.2),
                ("000003.SZ", cur, 10.1, 10.2),
                ("000004.SZ", prev, 10.0, 10.2),
                ("000004.SZ", cur, 9.8, 9.9),
            ]
            for row in rows:
                conn.execute(
                    text("INSERT INTO daily_quote VALUES (:t, :d, :c, :h)"),
                    {"t": row[0], "d": row[1], "c": row[2], "h": row[3]},
                )
    return engine


# ─────────────────── 开关 / ATR ───────────────────


def test_paper_trading_flag_default_off_and_truthy():
    assert is_paper_trading_enabled({}) is False
    assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": "false"}) is False
    assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": "0"}) is False
    assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": "maybe"}) is False
    for raw in ("1", "true", "TRUE", "yes", "on"):
        assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": raw}) is True


def test_atr_value_positive_and_short_history_none():
    value = compute_atr_value(_bars())
    assert value is not None and value > 0
    assert compute_atr_value(_bars(10)) is None
    assert compute_atr_value(None) is None
    assert compute_atr_value([{"high": None, "low": 1, "close": 1}]) is None


def test_size_buy_order_cash_cap_and_lot_rounding():
    shares, sizing = size_buy_order(
        price=20.0, atr=1.05, equity=51134.0, available_cash=51134.0, regime_mult=1.0
    )
    assert shares == 300
    assert sizing["shares"] == 300
    # 现金不足 1 手 → 0
    shares_small, _ = size_buy_order(
        price=20.0, atr=1.05, equity=51134.0, available_cash=2000.0, regime_mult=1.0
    )
    assert shares_small == 0
    # 合法输入非法 → 0（fail-closed）
    shares_bad, _ = size_buy_order(
        price=0, atr=1.0, equity=1000.0, available_cash=1000.0, regime_mult=1.0
    )
    assert shares_bad == 0


# ─────────────────── 计划：BUY ───────────────────


def test_buy_plan_uses_kelly_atr_sizing_and_sentiment_multiplier():
    plan = _plan(_report(buy=[_entry()]))
    assert len(plan["orders"]) == 1
    order = plan["orders"][0]
    assert order["ts_code"] == "002338.SZ"
    assert order["direction"] == "BUY"
    assert order["quantity"] == 300
    assert order["price"] == 20.0
    assert order["strategy_name"] == "combo-vwm-bbr"
    assert plan["sentiment"]["phase"] == "main_rally"
    assert plan["regime_mult"] == 1.0


def test_buy_plan_scales_down_when_sentiment_is_freeze():
    plan = _plan(_report(buy=[_entry()]), breadth=FREEZE_BREADTH)
    assert plan["sentiment"]["phase"] == "freeze"
    assert plan["regime_mult"] == 0.2
    assert len(plan["orders"]) == 1
    assert plan["orders"][0]["quantity"] == 100


def test_missing_breadth_blocks_new_buys_fail_closed():
    plan = _plan(_report(buy=[_entry()]), breadth=None)
    assert plan["orders"] == []
    assert plan["skipped"][0]["reason"] == "size_zero"
    assert plan["regime_mult"] == 0.0


def test_buy_plan_skip_reasons():
    report = _report(
        buy=[
            _entry("000001.SZ", executable=False),
            _entry("000002.SZ"),
            _entry("000003.SZ"),
            _entry("000004.SZ"),
            _entry("000005.SZ"),
        ]
    )
    plan = _plan(
        report,
        positions=[
            {
                "ts_code": "000002.SZ",
                "total_quantity": 100,
                "available_quantity": 100,
                "opened_at": date(2026, 12, 1),
            }
        ],
        orders_today=[("000003.SZ", "BUY")],
        lifecycle_status="retire",
    )
    reasons = {(s["ts_code"], s["direction"]): s["reason"] for s in plan["skipped"]}
    assert reasons[("000001.SZ", "BUY")] == "not_executable"
    assert reasons[("000002.SZ", "BUY")] == "already_held"
    assert reasons[("000003.SZ", "BUY")] == "duplicate_order"
    for code in ("000004.SZ", "000005.SZ"):
        assert reasons[(code, "BUY")] == "strategy_lifecycle_retire"
    assert plan["orders"] == []


def test_buy_plan_respects_max_positions():
    holdings = [
        {
            "ts_code": f"00000{i}.SZ",
            "total_quantity": 100,
            "available_quantity": 100,
            "opened_at": date(2026, 12, 1),
        }
        for i in (1, 2, 3)
    ]
    plan = _plan(
        _report(buy=[_entry("000004.SZ")]),
        positions=holdings,
        histories={"000004.SZ": _bars()},
    )
    assert plan["orders"] == []
    assert plan["skipped"][0]["reason"] == "max_positions"


def test_buy_plan_skips_atr_unavailable():
    plan = _plan(_report(buy=[_entry("002338.SZ")]), histories={"002338.SZ": _bars(5)})
    assert plan["orders"] == []
    assert plan["skipped"][0]["reason"] == "atr_unavailable"


def test_buy_plan_second_order_limited_by_remaining_cash():
    plan = _plan(
        _report(buy=[_entry("002338.SZ"), _entry("000001.SZ")]),
        available_cash=6200.0,
    )
    assert len(plan["orders"]) == 1
    assert {s["ts_code"]: s["reason"] for s in plan["skipped"]}["000001.SZ"] == "size_zero"


# ─────────────────── 计划：SELL ───────────────────


def test_sell_plan_full_close_with_t1_guard():
    report = _report(
        sell=[
            _entry("002338.SZ", signal="SELL"),
            _entry("000001.SZ", signal="SELL"),
            _entry("000002.SZ", signal="SELL"),
        ]
    )
    plan = _plan(
        report,
        positions=[
            {
                "ts_code": "002338.SZ",
                "total_quantity": 500,
                "available_quantity": 500,
                "opened_at": date(2026, 12, 18),
            },
            {
                "ts_code": "000001.SZ",
                "total_quantity": 300,
                "available_quantity": 300,
                "opened_at": date(2026, 12, 21),
            },
        ],
    )
    assert len(plan["orders"]) == 1
    order = plan["orders"][0]
    assert order["ts_code"] == "002338.SZ" and order["direction"] == "SELL"
    assert order["quantity"] == 500 and order["price"] == 20.0
    reasons = {(s["ts_code"], s["direction"]): s["reason"] for s in plan["skipped"]}
    assert reasons[("000001.SZ", "SELL")] == "t1_restricted"
    assert reasons[("000002.SZ", "SELL")] == "no_position"


# ─────────────────── 执行（SQLite 内存库 + stub submit） ───────────────────


def test_run_paper_trading_records_fill_and_writes_summary(tmp_path: Path):
    engine = _sqlite_engine()
    calls = []

    def fake_submit(payload):
        calls.append(payload)
        return {
            "code": 0,
            "success": True,
            "data": {
                "order_id": "ORD_T1",
                "status": "FILLED",
                "execution": {"success": True, "trade_id": "TRD_T1"},
            },
        }

    result = run_paper_trading(
        _report(buy=[_entry()]),
        histories={"002338.SZ": _bars()},
        engine=engine,
        output_dir=tmp_path,
        submit=fake_submit,
        now=datetime(2026, 12, 21, 9, 42, 0),
    )
    assert result["status"] == "ok"
    assert result["counts"] == {"planned": 1, "filled": 1, "rejected": 0, "skipped": 0}
    assert result["account_id"] == PAPER_ACCOUNT_ID == "SIM_001"
    assert len(calls) == 1
    assert calls[0]["account_id"] == "SIM_001"
    assert calls[0]["source"] == "PAPER"
    assert calls[0]["quantity"] == 200 or calls[0]["quantity"] % 100 == 0
    assert result["orders"][0]["order_id"] == "ORD_T1"
    assert result["orders"][0]["trade_id"] == "TRD_T1"
    summary_path = Path(result["summary_path"])
    assert summary_path.exists()
    assert "ORD_T1" in summary_path.read_text(encoding="utf-8")
    # 生命周期：无 signal_outcomes → probation（不阻止开仓）
    assert result["lifecycle"]["status"] == "probation"


def test_run_paper_trading_account_missing():
    engine = _sqlite_engine(with_account=False)
    result = run_paper_trading(
        _report(buy=[_entry()]),
        histories={"002338.SZ": _bars()},
        engine=engine,
        submit=lambda payload: {"success": True, "data": {"status": "FILLED"}},
    )
    assert result["status"] == "account_missing"
    assert result["counts"]["planned"] == 0


def test_run_paper_trading_counts_rejected_and_handles_exception():
    engine = _sqlite_engine()

    def reject(payload):
        return {"code": 0, "success": False, "message": "风控拦截", "data": {"status": "REJECTED"}}

    result = run_paper_trading(
        _report(buy=[_entry("002338.SZ"), _entry("000001.SZ")]),
        histories={"002338.SZ": _bars(), "000001.SZ": _bars()},
        engine=engine,
        submit=reject,
        now=datetime(2026, 12, 21, 9, 42, 0),
    )
    assert result["counts"]["planned"] >= 1
    assert result["counts"]["filled"] == 0
    assert result["counts"]["rejected"] == result["counts"]["planned"]
    assert all(o["ok"] is False for o in result["orders"])

    def boom(payload):
        raise RuntimeError("network down")

    result2 = run_paper_trading(
        _report(buy=[_entry()]),
        histories={"002338.SZ": _bars()},
        engine=engine,
        submit=boom,
        now=datetime(2026, 12, 21, 9, 42, 0),
    )
    assert result2["status"] == "ok"
    assert result2["counts"]["planned"] == 1
    assert result2["counts"]["filled"] == 0
    assert "submit_exception" in str(result2["orders"][0]["error"])


def test_load_breadth_approximation_from_daily_quote():
    engine = _sqlite_engine()
    with engine.connect() as conn:
        breadth = paper_trader._load_breadth(conn)
    assert breadth is not None
    assert breadth["basis"]["total"] == 4
    assert breadth["advance_count"] == 3
    assert breadth["decline_count"] == 1


def test_live_pipeline_calls_paper_trading_when_enabled(tmp_path, monkeypatch):
    import importlib.util

    from services import evidence_ledger as evidence_mod
    from services import param_grids
    from services import signal_ledger as ledger_mod

    module_path = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
    spec = importlib.util.spec_from_file_location("live_pipeline_paper_test", module_path)
    live = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(live)
    monkeypatch.setattr(param_grids, "_STOCK_PARAMS_CACHE", {})
    monkeypatch.setattr(param_grids, "_ensure_stock_params_loaded", lambda: None)
    snapshot = {
        "portfolio": {"cash": 1000.0, "positions": {}},
        "watchlist": [],
        "sources": {
            "portfolio": {"status": "healthy", "freshness": "fresh", "age_seconds": 5},
            "watchlist": {"status": "healthy", "freshness": "fresh", "age_seconds": 5},
        },
    }
    monkeypatch.setattr(live, "read_claw_snapshot", lambda read_watchlist=True: snapshot)
    monkeypatch.setattr(
        live,
        "build_stock_list",
        lambda s: [{"ts_code": "000001.SZ", "name": "平安银行", "source": "portfolio"}],
    )
    monkeypatch.setattr(
        live,
        "fetch_realtime_quotes",
        lambda stocks: {
            "000001.SZ": {"current_price": 10.5, "source_timestamp": "2026-12-18T10:00:00"}
        },
    )
    monkeypatch.setattr(
        live,
        "fetch_history",
        lambda ts_code: [{"trade_date": "2026-12-15", "high": 10.5, "low": 10.0, "close": 10.2}],
    )
    monkeypatch.setattr(
        live,
        "compute_signals",
        lambda ts, hist, rt: {
            "combo": {"signal": 1, "latest_buy": 1, "latest_sell": 0},
            "vwm": {"signal": 1},
            "bbr": {"signal": 0},
            "realtime": rt,
        },
    )
    monkeypatch.setattr(
        ledger_mod,
        "persist_report_signals",
        lambda report: {"status": "ok", "inserted": 1, "skipped": 0, "run_id": "r"},
    )
    monkeypatch.setattr(
        evidence_mod,
        "persist_report_evidence",
        lambda report: {"status": "ok", "inserted": 1, "skipped": 0},
    )
    paper_calls = []
    monkeypatch.setattr(paper_trader, "is_paper_trading_enabled", lambda env=None: True)
    monkeypatch.setattr(
        paper_trader,
        "run_paper_trading",
        lambda report, **kwargs: (
            paper_calls.append((report, kwargs)) or {"status": "ok", "counts": {}}
        ),
    )
    out = tmp_path / "sig.json"
    monkeypatch.setattr("sys.argv", ["live_pipeline.py", "--output", str(out)])
    assert live.main() == 0
    assert len(paper_calls) == 1
    captured_report, kwargs = paper_calls[0]
    assert captured_report["buy"][0]["ts_code"] == "000001.SZ"
    assert "000001.SZ" in kwargs["histories"]
    assert kwargs["output_dir"] == tmp_path
