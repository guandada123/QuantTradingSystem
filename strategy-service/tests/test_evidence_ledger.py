"""5-1：点时证据账本（evidence_log：point_in_time + 原文样本可回源）测试。"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from models.database import Base, get_db
from repositories import evidence_repo
from services import evidence_ledger, signal_ledger
from services.evidence_ledger import (
    EVIDENCE_TYPE_LIVE_SIGNAL_INPUT,
    build_evidence_record,
    collect_report_evidence,
    persist_report_evidence,
)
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
        "vwm": {"signal": 1},
        "bbr": {"signal": 0},
        "realtime": {"current_price": 10.5, "source_timestamp": "2026-12-18T13:10:00"},
        "signal_status": "valid",
        "executable": True,
        "as_of": "2026-12-18T13:10:00",
    }
    base.update(extra)
    return base


def _report(buy=None, sell=None, **extra) -> dict:
    report = {
        "trade_date": "2026-12-18",
        "generated_at": "2026-12-18T13:10:05.338101",
        "buy": buy if buy is not None else [_entry()],
        "sell": sell if sell is not None else [],
    }
    report.update(extra)
    return report


def test_build_evidence_record_exact_point_in_time_and_hash():
    report = _report()
    sig_rec = signal_ledger.collect_signal_records(report)[0]
    ev = build_evidence_record(report["buy"][0], report, sig_rec["signal_id"])

    assert ev["signal_id"] == sig_rec["signal_id"]
    assert ev["evidence_type"] == EVIDENCE_TYPE_LIVE_SIGNAL_INPUT
    assert ev["pit_status"] == "exact"
    assert ev["point_in_time"].isoformat() == "2026-12-18T13:10:00"
    assert ev["ts_code"] == "000001.SZ"
    assert ev["source"] == "tencent_quote"
    assert ev["trade_date"].isoformat() == "2026-12-18"
    assert "combo-vwm-bbr BUY 000001.SZ" in ev["claim"]
    assert ev["source_ref"].endswith(":000001.SZ:BUY")
    raw = json.loads(ev["raw_sample"])
    assert raw["combo_signal"] == "BUY"
    assert ev["content_hash"] == hashlib.sha256(ev["raw_sample"].encode("utf-8")).hexdigest()
    # 稳定：重复构建得到相同 evidence_id / dedupe_key
    again = build_evidence_record(report["buy"][0], report, sig_rec["signal_id"])
    assert again["evidence_id"] == ev["evidence_id"]
    assert again["dedupe_key"] == ev["dedupe_key"]


def test_point_in_time_fallback_and_missing_statuses():
    sig_id = uuid.uuid4()
    no_as_of = _entry()
    no_as_of.pop("as_of")
    report = _report(buy=[no_as_of])
    ev = build_evidence_record(no_as_of, report, sig_id)
    assert ev["pit_status"] == "derived_fallback"
    assert ev["point_in_time"].isoformat() == "2026-12-18T13:10:05.338101"
    assert ev["source"] == "tencent_quote"

    report_no_gen = {"trade_date": "2026-12-18", "buy": [no_as_of], "sell": []}
    ev_missing = build_evidence_record(no_as_of, report_no_gen, sig_id)
    assert ev_missing["pit_status"] == "missing"
    assert ev_missing["point_in_time"] is None
    assert "pit_status=missing" in ev_missing["claim"]


def test_persist_is_idempotent_and_queryable():
    session = _memory_session()
    report = _report(
        buy=[_entry()],
        sell=[_entry("600519.SH", "SELL")],
    )
    first = persist_report_evidence(report, db=session)
    assert first == {"status": "ok", "candidates": 2, "inserted": 2, "skipped": 0}
    second = persist_report_evidence(report, db=session)
    assert second == {"status": "ok", "candidates": 2, "inserted": 0, "skipped": 2}

    items, total = evidence_repo.list_evidence(session)
    assert total == 2
    assert {item["ts_code"] for item in items} == {"000001.SZ", "600519.SH"}
    only_buy, total_buy = evidence_repo.list_evidence(session, ts_code="000001.sz")
    assert total_buy == 1 and only_buy[0]["ts_code"] == "000001.SZ"
    by_type, _ = evidence_repo.list_evidence(session, evidence_type=EVIDENCE_TYPE_LIVE_SIGNAL_INPUT)
    assert len(by_type) == 2
    signal_id = only_buy[0]["signal_id"]
    by_signal, _ = evidence_repo.list_evidence(session, signal_id=signal_id)
    assert len(by_signal) == 1 and by_signal[0]["signal_id"] == signal_id
    assert evidence_repo.list_evidence(session, signal_id="not-a-uuid") == ([], 0)

    detail = evidence_repo.get_by_evidence_id(session, only_buy[0]["evidence_id"])
    assert detail is not None
    assert detail["raw_sample"]["ts_code"] == "000001.SZ"
    assert detail["content_hash"] == only_buy[0]["content_hash"]
    assert evidence_repo.get_by_evidence_id(session, str(uuid.uuid4())) is None
    assert evidence_repo.get_by_evidence_id(session, "bad-id") is None


def test_collect_report_evidence_skips_hold_entries():
    report = _report(buy=[_entry()], sell=[_entry("600519.SH", "SELL")])
    records = collect_report_evidence(report)
    assert len(records) == 2
    assert {r["ts_code"] for r in records} == {"000001.SZ", "600519.SH"}
    assert all(r["pit_status"] == "exact" for r in records)


def test_persist_error_is_fail_soft_and_sanitized(monkeypatch):
    def boom(db, records):
        raise RuntimeError("connect postgresql://user:password@localhost/qts failed")

    monkeypatch.setattr(evidence_repo, "insert_records", boom)
    result = persist_report_evidence(_report(), db=object())
    assert result["status"] == "error"
    assert result["inserted"] == 0
    assert "password" not in result["error"]
    assert "://***@" in result["error"]


@pytest.fixture
def evidence_client():
    session = _memory_session()
    persist_report_evidence(_report(buy=[_entry()], sell=[_entry("600519.SH", "SELL")]), db=session)
    from main import app

    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user"}
    yield TestClient(app), session
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_api_evidence_list_and_detail(evidence_client):
    client, _ = evidence_client
    resp = client.get("/api/v1/signals/evidence")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["code"] == 0
    data = payload["data"]
    assert data["ledger"]["table_ready"] is True
    assert data["total"] == 2
    assert len(data["evidence"]) == 2
    sample = data["evidence"][0]
    assert sample["pit_status"] == "exact"
    assert isinstance(sample["raw_sample"], dict)

    filtered = client.get("/api/v1/signals/evidence?ts_code=000001.SZ").json()["data"]
    assert filtered["total"] == 1
    assert filtered["filters"] == {"ts_code": "000001.SZ"}

    detail = client.get(f"/api/v1/signals/evidence/{sample['evidence_id']}").json()["data"]
    assert detail["found"] is True
    assert detail["evidence_id"] == sample["evidence_id"]
    assert isinstance(detail["raw_sample"], dict)

    missing = client.get(f"/api/v1/signals/evidence/{uuid.uuid4()}").json()["data"]
    assert missing["found"] is False
    assert missing["ledger"]["table_ready"] is True

    bad = client.get("/api/v1/signals/evidence/not-a-uuid").json()["data"]
    assert bad["found"] is False


def test_api_evidence_handles_missing_table_gracefully():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    session = sessionmaker(bind=engine)()
    from main import app

    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user"}
    try:
        client = TestClient(app)
        payload = client.get("/api/v1/signals/evidence").json()["data"]
        assert payload["evidence"] == []
        assert payload["total"] == 0
        assert payload["ledger"]["table_ready"] is False
        assert "不代表从未有信号" in payload["ledger"]["note"]
        detail = client.get(f"/api/v1/signals/evidence/{uuid.uuid4()}").json()["data"]
        assert detail["found"] is False
        assert detail["ledger"]["table_ready"] is False
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_live_pipeline_calls_evidence_persistence(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    from services import param_grids
    from services import signal_ledger as ledger_mod

    module_path = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
    spec = importlib.util.spec_from_file_location("live_pipeline_evidence_test", module_path)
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
    monkeypatch.setattr(live, "fetch_history", lambda ts_code: [{"trade_date": "2026-12-15"}])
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
        lambda report: {"status": "ok", "inserted": 0, "skipped": 1, "run_id": "r"},
    )
    calls = []
    monkeypatch.setattr(
        evidence_ledger,
        "persist_report_evidence",
        lambda report: calls.append(report) or {"status": "ok", "inserted": 1, "skipped": 0},
    )
    out = tmp_path / "sig.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 0
    assert len(calls) == 1
    assert calls[0]["buy"][0]["ts_code"] == "000001.SZ"
    assert out.exists()
