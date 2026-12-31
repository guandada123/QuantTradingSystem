"""3-1a：信号账本（signal_log）构建/幂等写入/API 读取回归测试。"""

from __future__ import annotations

import importlib.util
import json
import uuid
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from models.database import Base, get_db
from models.models import SignalLog
from repositories import signal_log_repo
from services import signal_ledger
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from shared.auth import get_current_user


def _memory_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _entry(ts_code: str = "000001.SZ", direction: str = "BUY", **extra) -> dict:
    base = {
        "ts_code": ts_code,
        "name": "平安银行",
        "source": "watchlist",
        "combo_signal": direction,
        "combo_confidence": 1,
        "vwm": {"signal": 1, "latest_buy": 2, "latest_sell": 0},
        "bbr": {"signal": 0, "latest_buy": 0, "latest_sell": 1},
        "realtime": {"current_price": 10.5, "source_timestamp": "2026-12-18T13:10:00"},
        "signal_status": "valid",
        "executable": True,
        "invalid_reasons": [],
        "as_of": "2026-12-18T13:10:00",
    }
    base.update(extra)
    return base


def _report(buy=None, sell=None, **extra) -> dict:
    report = {
        "generated_at": "2026-12-18T13:10:05.338101",
        "trade_date": "2026-12-18",
        "as_of": "2026-12-18T13:10:00",
        "buy": buy if buy is not None else [_entry()],
        "sell": sell if sell is not None else [],
        "all": [],
    }
    report.update(extra)
    return report


def test_build_signal_record_fields_and_stable_ids():
    report = _report()
    first = signal_ledger.build_signal_record(report["buy"][0], report)
    second = signal_ledger.build_signal_record(report["buy"][0], report)

    assert first["signal_id"] == second["signal_id"]
    assert first["idempotency_key"] == second["idempotency_key"]
    assert isinstance(first["signal_id"], uuid.UUID)
    assert first["ts_code"] == "000001.SZ"
    assert first["trade_date"] == date(2026, 12, 18)
    assert first["strategy_name"] == "combo-vwm-bbr"
    assert first["strategy_version"] == "2.1"
    assert first["direction"] == "BUY"
    assert first["confidence"] == 1.0
    assert "非校准概率" in first["confidence_definition"]
    assert first["signal_status"] == "valid"
    assert first["executable"] is True
    assert first["input_asof"].isoformat() == "2026-12-18T13:10:00"
    assert first["quote_source"] == "tencent"
    assert first["source"] == "watchlist"
    assert first["raw_signal"]["vwm"]["signal"] == 1
    assert first["run_id"] == signal_ledger.compute_run_id(report)


def test_idempotency_key_granularity():
    key_buy = signal_ledger.compute_idempotency_key(
        date(2026, 12, 18), "000001.sz", "combo-vwm-bbr", "2.1", "BUY"
    )
    assert key_buy == signal_ledger.compute_idempotency_key(
        "2026-12-18", "000001.SZ", "combo-vwm-bbr", "2.1", "buy"
    )
    key_sell = signal_ledger.compute_idempotency_key(
        date(2026, 12, 18), "000001.SZ", "combo-vwm-bbr", "2.1", "SELL"
    )
    assert key_sell != key_buy
    assert key_sell != signal_ledger.compute_idempotency_key(
        date(2026, 12, 19), "000001.SZ", "combo-vwm-bbr", "2.1", "SELL"
    )
    assert key_buy != signal_ledger.compute_idempotency_key(
        date(2026, 12, 18), "000001.SZ", "combo-vwm-bbr", "2.2", "BUY"
    )


def test_run_id_stable_for_same_report_and_differs_by_generated_at():
    r1 = _report()
    r2 = _report()
    r3 = _report(generated_at="2026-12-18T13:11:00.000000")
    assert signal_ledger.compute_run_id(r1) == signal_ledger.compute_run_id(r2)
    assert signal_ledger.compute_run_id(r1) != signal_ledger.compute_run_id(r3)
    assert signal_ledger.compute_run_id({"run_id": "explicit-run-1"}) == "explicit-run-1"


def test_persist_is_idempotent():
    session = _memory_session()
    report = _report(buy=[_entry()], sell=[_entry("600519.SH", "SELL")])

    first = signal_ledger.persist_report_signals(report, db=session)
    assert first["status"] == "ok"
    assert (first["candidates"], first["inserted"], first["skipped"]) == (2, 2, 0)

    second = signal_ledger.persist_report_signals(report, db=session)
    assert second["status"] == "ok"
    assert (second["candidates"], second["inserted"], second["skipped"]) == (2, 0, 2)
    assert session.query(SignalLog).count() == 2
    rows = session.query(SignalLog).order_by(SignalLog.ts_code).all()
    assert {r.direction for r in rows} == {"BUY", "SELL"}
    assert len({str(r.signal_id) for r in rows}) == 2


def test_legacy_report_without_a4_fields_marks_unknown():
    legacy_entry = {
        "ts_code": "002338.SZ",
        "name": "奥普光电",
        "source": "watchlist",
        "combo_signal": "BUY",
        "combo_confidence": 1,
        "vwm": {"signal": 1},
        "bbr": {"signal": 0},
        "realtime": {},
    }
    report = {
        "generated_at": "2026-12-18T13:10:05.338101",
        "trade_date": "2026-12-18",
        "buy": [legacy_entry],
        "sell": [],
    }
    record = signal_ledger.collect_signal_records(report)[0]
    assert record["signal_status"] == "unknown"
    assert record["executable"] is None
    assert record["input_asof"] is None
    assert record["quote_source"] == "unknown"


def test_non_actionable_or_empty_report_is_not_recorded():
    assert signal_ledger.collect_signal_records(_report(buy=[], sell=[])) == []
    result = signal_ledger.persist_report_signals(_report(buy=[], sell=[]))
    assert result == {
        "status": "ok",
        "run_id": signal_ledger.compute_run_id(_report(buy=[], sell=[])),
        "candidates": 0,
        "inserted": 0,
        "skipped": 0,
    }
    # 误把 HOLD 塞进 buy 列表 → fail-soft 返回 error，不抛异常
    bad = _report(buy=[_entry(direction="HOLD")])
    result = signal_ledger.persist_report_signals(bad)
    assert result["status"] == "error"
    assert "BUY/SELL" in result["error"]


def test_persist_error_is_fail_soft_and_sanitized(monkeypatch):
    def boom(db, records):
        raise RuntimeError("connect postgresql://user:secret@db-host:5432/qts failed")

    monkeypatch.setattr(signal_log_repo, "insert_records", boom)
    result = signal_ledger.persist_report_signals(_report(), db=object())
    assert result["status"] == "error"
    assert result["inserted"] == 0
    assert "secret" not in result["error"]
    assert "://***@" in result["error"]


def test_persist_returns_error_when_table_missing():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    session = sessionmaker(bind=engine)()
    result = signal_ledger.persist_report_signals(_report(), db=session)
    assert result["status"] == "error"
    assert result["inserted"] == 0


@pytest.fixture
def api_client():
    session = _memory_session()
    signal_ledger.persist_report_signals(
        _report(buy=[_entry()], sell=[_entry("600519.SH", "SELL")]), db=session
    )
    from main import app

    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user"}
    yield TestClient(app), session
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_api_list_and_detail_reads_ledger(api_client):
    client, _ = api_client
    resp = client.get("/api/v1/signals/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["code"] == 0
    payload = data["data"]
    assert payload["ledger"]["table_ready"] is True
    assert payload["total"] == 2
    assert {s["ts_code"] for s in payload["signals"]} == {"000001.SZ", "600519.SH"}
    sample = payload["signals"][0]
    assert sample["signal_type"] in {"BUY", "SELL"}
    assert sample["price"] > 0
    assert sample["strategy_name"] == "combo-vwm-bbr"

    filtered = client.get("/api/v1/signals/?ts_code=600519.SH&signal_type=SELL&limit=5").json()
    assert filtered["data"]["total"] == 1
    assert filtered["data"]["signals"][0]["direction"] == "SELL"

    none_hit = client.get("/api/v1/signals/?strategy=not-exist").json()
    assert none_hit["data"]["total"] == 0

    signal_id = sample["signal_id"]
    detail = client.get(f"/api/v1/signals/{signal_id}").json()["data"]
    assert detail["found"] is True
    assert detail["signal_id"] == signal_id
    assert detail["analysis"]["combo_signal"] == sample["direction"]

    missing = client.get(f"/api/v1/signals/{uuid.uuid4()}").json()["data"]
    assert missing["found"] is False
    assert missing["ledger"]["table_ready"] is True
    bad_id = client.get("/api/v1/signals/not-a-uuid").json()["data"]
    assert bad_id["found"] is False


def test_api_handles_missing_table_gracefully():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    session = sessionmaker(bind=engine)()
    from main import app

    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user"}
    try:
        client = TestClient(app)
        resp = client.get("/api/v1/signals/")
        assert resp.status_code == 200
        payload = resp.json()["data"]
        assert payload["signals"] == []
        assert payload["ledger"]["table_ready"] is False
        assert "不代表从未有信号" in payload["ledger"]["note"]
        detail = client.get(f"/api/v1/signals/{uuid.uuid4()}").json()["data"]
        assert detail["found"] is False
        assert detail["ledger"]["table_ready"] is False
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_live_pipeline_main_calls_ledger_and_survives_failure(tmp_path, monkeypatch):
    module_path = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
    spec = importlib.util.spec_from_file_location("live_pipeline_ledger_test", module_path)
    live = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(live)

    from services import param_grids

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
    monkeypatch.setattr(live, "fetch_history", lambda ts_code: [{"trade_date": "2026-12-15"}])
    monkeypatch.setattr(
        live,
        "compute_signals",
        lambda ts, hist, rt: {
            "combo": {"signal": 1, "latest_buy": 1, "latest_sell": 0},
            "vwm": {"signal": 1, "latest_buy": 1, "latest_sell": 0},
            "bbr": {"signal": 0, "latest_buy": 0, "latest_sell": 0},
            "realtime": rt,
        },
    )

    calls = []
    monkeypatch.setattr(
        signal_ledger,
        "persist_report_signals",
        lambda report: calls.append(report) or {"status": "ok", "inserted": 1, "skipped": 0},
    )
    out = tmp_path / "sig.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 0
    assert len(calls) == 1
    assert calls[0]["buy"][0]["ts_code"] == "000001.SZ"
    assert json.loads(out.read_text(encoding="utf-8"))["summary"]["buy_signals"] == 1

    # 账本写入抛异常也不改变退出码与输出文件
    def explode(report):
        raise RuntimeError("ledger down")

    monkeypatch.setattr(signal_ledger, "persist_report_signals", explode)
    out2 = tmp_path / "sig2.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out2)]
    )
    assert live.main() == 0
    assert out2.exists()
