"""模拟盘纸面成交（services.paper_trader，2026-12-20 授权；2026-12-21 不做限制）测试。"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from services import paper_trader
from services.paper_trader import (
    PAPER_ACCOUNT_ID,
    build_paper_plan,
    is_paper_trading_enabled,
    max_lots_with_budget,
    run_paper_trading,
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


def _entry(
    ts_code: str = "002338.SZ",
    *,
    executable: bool = True,
    price: float | None = 20.0,
    signal: str = "BUY",
) -> dict:
    realtime: dict = {"source_timestamp": "2026-12-21T09:42:00"}
    if price is not None:
        realtime["current_price"] = price
    return {
        "ts_code": ts_code,
        "name": "测试股",
        "source": "optimized_pool",
        "combo_signal": signal,
        "combo_confidence": 1,
        "realtime": realtime,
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
                "available_quantity INTEGER, opened_at TIMESTAMP, cost_price REAL, "
                "current_price REAL, market_value REAL)"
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


# ─────────────────── 开关 / 预算整手 ───────────────────


def test_paper_trading_flag_default_off_and_truthy():
    assert is_paper_trading_enabled({}) is False
    assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": "false"}) is False
    assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": "0"}) is False
    assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": "maybe"}) is False
    for raw in ("1", "true", "TRUE", "yes", "on"):
        assert is_paper_trading_enabled({"PAPER_TRADE_ENABLED": raw}) is True


def test_max_lots_with_budget_rounds_down_and_counts_commission():
    # 51134 / (20*100) = 25.567 → 25 手；50000 + 15 佣金 ≤ 51134
    assert max_lots_with_budget(20.0, 51134.0) == 25
    # 1 手金额 2000 + 佣金 5 = 2005 > 2000 → 买不了
    assert max_lots_with_budget(20.0, 2000.0) == 0
    assert max_lots_with_budget(20.0, 2005.0) == 1
    assert max_lots_with_budget(0, 10000.0) == 0
    assert max_lots_with_budget(20.0, 0.0) == 0


# ─────────────────── 计划：BUY（不做限制） ───────────────────


def test_buy_plan_uses_all_cash_and_ignores_research_gates():
    """executable=False / 情绪 freeze / 生命周期 retire 都不再阻止买入。"""
    plan = _plan(
        _report(buy=[_entry(executable=False)]),
        breadth=FREEZE_BREADTH,
        lifecycle_status="retire",
    )
    assert plan["unrestricted"] is True
    assert plan["sentiment"]["phase"] == "freeze"
    assert len(plan["orders"]) == 1
    order = plan["orders"][0]
    assert order["ts_code"] == "002338.SZ"
    assert order["direction"] == "BUY"
    assert order["quantity"] == 2500
    assert order["price"] == 20.0
    assert order["strategy_name"] == "combo-vwm-bbr"
    assert order["signal_executable"] is False
    assert order["sizing"] == {"budget": 51134.0, "lots": 25}


def test_buy_plan_missing_breadth_does_not_block():
    plan = _plan(_report(buy=[_entry()]), breadth=None)
    assert len(plan["orders"]) == 1
    assert plan["orders"][0]["quantity"] == 2500


def test_buy_plan_splits_cash_equally_and_allows_addon():
    """两只 BUY 信号等分现金；已持仓也可继续加仓（不做限制）。"""
    plan = _plan(
        _report(buy=[_entry("002338.SZ", price=20.0), _entry("000001.SZ", price=10.0)]),
        positions=[
            {
                "ts_code": "002338.SZ",
                "total_quantity": 500,
                "available_quantity": 500,
                "opened_at": date(2026, 12, 1),
            }
        ],
    )
    assert plan["context"]["per_buy_budget"] == 25567.0
    by_code = {o["ts_code"]: o for o in plan["orders"]}
    assert set(by_code) == {"002338.SZ", "000001.SZ"}
    assert by_code["002338.SZ"]["quantity"] == 1200  # 24000 + 7.2 ≤ 25567
    assert by_code["000001.SZ"]["quantity"] == 2500  # 25000 + 7.5 ≤ 25567


def test_buy_plan_does_not_limit_position_count():
    holdings = [
        {
            "ts_code": f"60000{i}.SH",
            "total_quantity": 100,
            "available_quantity": 100,
            "opened_at": date(2026, 12, 1),
        }
        for i in range(1, 6)
    ]
    plan = _plan(_report(buy=[_entry("000004.SZ")]), positions=holdings)
    assert len(plan["orders"]) == 1
    assert plan["orders"][0]["ts_code"] == "000004.SZ"


def test_buy_plan_skip_reasons():
    report = _report(
        buy=[
            _entry("000001.SZ", price=None),
            _entry("000002.SZ"),
            _entry("000003.SZ"),
        ]
    )
    plan = _plan(
        report,
        orders_today=[("000002.SZ", "BUY")],
        available_cash=500.0,
    )
    reasons = {(s["ts_code"], s["direction"]): s["reason"] for s in plan["skipped"]}
    assert reasons[("000001.SZ", "BUY")] == "price_missing"
    assert reasons[("000002.SZ", "BUY")] == "duplicate_order"
    assert reasons[("000003.SZ", "BUY")] == "insufficient_cash"
    assert plan["orders"] == []


# ─────────────────── 计划：SELL ───────────────────


def test_sell_plan_full_close_with_t1_guard():
    report = _report(
        sell=[
            _entry("002338.SZ", signal="SELL", executable=False),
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
        engine=engine,
        output_dir=tmp_path,
        submit=fake_submit,
        now=datetime(2026, 12, 21, 9, 42, 0),
    )
    assert result["status"] == "ok"
    assert result["unrestricted"] is True
    assert result["counts"] == {"planned": 1, "filled": 1, "rejected": 0, "skipped": 0}
    assert result["account_id"] == PAPER_ACCOUNT_ID == "SIM_001"
    assert len(calls) == 1
    assert calls[0]["account_id"] == "SIM_001"
    assert calls[0]["source"] == "PAPER"
    assert calls[0]["quantity"] == 2500
    assert result["orders"][0]["order_id"] == "ORD_T1"
    assert result["orders"][0]["trade_id"] == "TRD_T1"
    summary_path = Path(result["summary_path"])
    assert summary_path.exists()
    assert "ORD_T1" in summary_path.read_text(encoding="utf-8")
    assert result["lifecycle"]["status"] == "probation"


def test_run_paper_trading_account_missing():
    engine = _sqlite_engine(with_account=False)
    result = run_paper_trading(
        _report(buy=[_entry()]),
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
        engine=engine,
        submit=reject,
        now=datetime(2026, 12, 21, 9, 42, 0),
    )
    assert result["counts"]["planned"] == 2
    assert result["counts"]["filled"] == 0
    assert result["counts"]["rejected"] == 2
    assert all(o["ok"] is False for o in result["orders"])

    def boom(payload):
        raise RuntimeError("network down")

    result2 = run_paper_trading(
        _report(buy=[_entry()]),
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
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 0
    assert len(paper_calls) == 1
    captured_report, kwargs = paper_calls[0]
    assert captured_report["buy"][0]["ts_code"] == "000001.SZ"
    assert kwargs["output_dir"] == tmp_path
