"""3-1b：信号胜率对账（T+1/T+3/T+5 按 daily_quote 结算）回归测试。"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient
from models.database import Base, get_db
from models.models import DailyQuote, SignalLog, SignalOutcome
from services import signal_ledger
from services.signal_outcomes import (
    compute_outcome,
    confidence_bucket,
    settle_signal_outcomes,
    summarize_outcomes,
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


def _add_signal(
    db,
    trade_date: str,
    ts_code: str,
    direction: str = "BUY",
    *,
    confidence: float = 1.0,
    as_of: str | None = None,
):
    entry = {
        "ts_code": ts_code,
        "name": ts_code,
        "source": "manual",
        "combo_signal": direction,
        "combo_confidence": confidence,
        "realtime": {"current_price": 10.0},
        "signal_status": "valid",
        "executable": True,
        "as_of": as_of or f"{trade_date}T10:00:00",
    }
    report = {
        "trade_date": trade_date,
        "generated_at": f"{trade_date}T13:10:00",
        "buy": [entry] if direction == "BUY" else [],
        "sell": [entry] if direction == "SELL" else [],
    }
    rec = signal_ledger.build_signal_record(entry, report, default_direction=direction)
    row = SignalLog(**rec)
    db.add(row)
    db.commit()
    return row


def _add_quote(db, ts_code: str, day: str, close: float):
    db.add(DailyQuote(ts_code=ts_code, trade_date=date.fromisoformat(day), close=close))
    db.commit()


_CLOSES = [
    (date(2026, 12, 15), 10.0),
    (date(2026, 12, 16), 10.5),
    (date(2026, 12, 17), 11.0),
    (date(2026, 12, 18), 9.5),
    (date(2026, 12, 21), 10.2),
]


def test_compute_outcome_buy_sell_horizons_and_statuses():
    buy_signal = {
        "signal_id": "11111111-1111-1111-1111-111111111111",
        "trade_date": date(2026, 12, 15),
        "ts_code": "000001.SZ",
        "strategy_name": "combo-vwm-bbr",
        "strategy_version": "2.1",
        "direction": "BUY",
        "confidence": 1.0,
    }
    t1 = compute_outcome(buy_signal, _CLOSES, 1)
    assert t1["status"] == "settled"
    assert t1["base_close"] == 10.0 and t1["settle_close"] == 10.5
    assert t1["raw_return"] == 0.05 and t1["adjusted_return"] == 0.05 and t1["is_win"] is True
    assert t1["settle_date"] == date(2026, 12, 16)

    t3 = compute_outcome(buy_signal, _CLOSES, 3)
    assert t3["settle_date"] == date(2026, 12, 18)
    assert t3["raw_return"] == -0.05 and t3["adjusted_return"] == -0.05 and t3["is_win"] is False

    t5 = compute_outcome(buy_signal, _CLOSES, 5)
    assert t5["status"] == "pending"
    assert t5["adjusted_return"] is None and t5["is_win"] is None

    sell_signal = {**buy_signal, "direction": "SELL"}
    s1 = compute_outcome(sell_signal, _CLOSES, 1)
    assert s1["adjusted_return"] == -0.05 and s1["is_win"] is False
    s3 = compute_outcome(sell_signal, _CLOSES, 3)
    assert s3["adjusted_return"] == 0.05 and s3["is_win"] is True

    no_base = {**buy_signal, "trade_date": date(2026, 12, 14)}
    assert compute_outcome(no_base, _CLOSES, 1)["status"] == "no_data"


def test_compute_outcome_flat_is_not_win():
    flat_closes = [(date(2026, 12, 15), 10.0), (date(2026, 12, 16), 10.0)]
    signal = {
        "signal_id": "11111111-1111-1111-1111-111111111111",
        "trade_date": date(2026, 12, 15),
        "ts_code": "000001.SZ",
        "strategy_name": "combo-vwm-bbr",
        "strategy_version": "2.1",
        "direction": "BUY",
        "confidence": 1.0,
    }
    result = compute_outcome(signal, flat_closes, 1)
    assert result["adjusted_return"] == 0.0
    assert result["is_win"] is False


def test_settle_idempotent_and_pending_updates_to_settled():
    db = _memory_session()
    _add_signal(db, "2026-12-15", "000001.SZ", "BUY")
    _add_quote(db, "000001.SZ", "2026-12-15", 10.0)
    _add_quote(db, "000001.SZ", "2026-12-16", 10.5)

    first = settle_signal_outcomes(db)
    assert first["signals"] == 1
    assert first["rows_inserted"] == 3 and first["rows_updated"] == 0
    assert first["status_counts"] == {"settled": 1, "pending": 2, "no_data": 0}
    assert db.query(SignalOutcome).count() == 3

    second = settle_signal_outcomes(db)
    assert second["rows_inserted"] == 0 and second["rows_updated"] == 0
    assert second["rows_unchanged"] == 3

    for day, close in (("2026-12-17", 11.0), ("2026-12-18", 9.5), ("2026-12-21", 10.2)):
        _add_quote(db, "000001.SZ", day, close)
    third = settle_signal_outcomes(db)
    # 12-16..12-21 共 4 个后续交易日：T+3 结算，T+5 仍 pending
    assert third["rows_updated"] == 1 and third["rows_unchanged"] == 2
    assert third["status_counts"] == {"settled": 2, "pending": 1, "no_data": 0}
    t3 = db.query(SignalOutcome).filter(SignalOutcome.horizon_days == 3).one()
    assert t3.status == "settled"
    assert float(t3.adjusted_return) == -0.05

    _add_quote(db, "000001.SZ", "2026-12-22", 10.0)
    fourth = settle_signal_outcomes(db)
    assert fourth["rows_updated"] == 1 and fourth["rows_unchanged"] == 2
    assert fourth["status_counts"] == {"settled": 3, "pending": 0, "no_data": 0}


def test_summarize_groups_winrate_avg_and_low_sample():
    db = _memory_session()
    _add_signal(db, "2026-12-15", "000001.SZ", "BUY")
    _add_signal(db, "2026-12-15", "600519.SH", "SELL")
    _add_signal(db, "2026-12-15", "000002.SZ", "BUY")  # 无行情 → no_data
    # 000001 T+1 涨 5%（BUY 胜）；600519 T+1 跌 4%（SELL 胜）
    _add_quote(db, "000001.SZ", "2026-12-15", 10.0)
    _add_quote(db, "000001.SZ", "2026-12-16", 10.5)
    _add_quote(db, "600519.SH", "2026-12-15", 100.0)
    _add_quote(db, "600519.SH", "2026-12-16", 96.0)
    settle_signal_outcomes(db)

    summary = summarize_outcomes(db, horizon=1, min_samples=2)
    assert summary["horizon_days"] == 1
    assert summary["total"] == 3
    assert summary["settled"] == 2 and summary["no_data"] == 1 and summary["pending"] == 0
    assert len(summary["groups"]) == 1
    group = summary["groups"][0]
    assert group["n"] == 2
    assert group["win_rate"] == 1.0
    assert group["avg_adjusted_return"] == pytest.approx((0.05 + 0.04) / 2, abs=1e-6)
    assert group["low_sample"] is False
    assert summary["confidence_note"]

    low = summarize_outcomes(db, horizon=1, min_samples=10)
    assert low["groups"][0]["low_sample"] is True

    other = summarize_outcomes(db, horizon=1, strategy="no-such-strategy")
    assert other["groups"] == []

    with pytest.raises(ValueError):
        summarize_outcomes(db, horizon=2)


def test_confidence_bucket_boundaries():
    assert confidence_bucket(None) == "unknown"
    assert confidence_bucket(0.0) == "0.0-0.5"
    assert confidence_bucket(0.49) == "0.0-0.5"
    assert confidence_bucket(0.5) == "0.5-0.8"
    assert confidence_bucket(0.79) == "0.5-0.8"
    assert confidence_bucket(0.8) == "0.8-1.0"
    assert confidence_bucket(1.0) == "0.8-1.0"
    assert confidence_bucket(1.5) == "unknown"


@pytest.fixture
def outcomes_client():
    db = _memory_session()
    _add_signal(db, "2026-12-15", "000001.SZ", "BUY")
    _add_quote(db, "000001.SZ", "2026-12-15", 10.0)
    _add_quote(db, "000001.SZ", "2026-12-16", 10.5)
    settle_signal_outcomes(db)
    from main import app

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user"}
    yield TestClient(app), db
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def test_api_outcomes_route_and_validation(outcomes_client):
    client, _ = outcomes_client
    resp = client.get("/api/v1/signals/outcomes?horizon=1&min_samples=1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["code"] == 0
    payload = data["data"]
    assert payload["horizon_days"] == 1
    assert payload["groups"][0]["n"] == 1
    assert payload["groups"][0]["win_rate"] == 1.0
    assert payload["groups"][0]["confidence_bucket"] == "0.8-1.0"
    assert payload["definition"]

    bad = client.get("/api/v1/signals/outcomes?horizon=2")
    assert bad.status_code == 422

    t5 = client.get("/api/v1/signals/outcomes?horizon=5").json()["data"]
    assert t5["pending"] == 1
    assert t5["groups"] == []


def test_scheduler_job_and_registration():
    from services.scheduler.engine import TaskSchedulerService
    from services.scheduler.jobs.signal_jobs import settle_signal_outcomes as job
    from services.scheduler.registry import register_default_tasks

    scheduler = TaskSchedulerService()
    register_default_tasks(scheduler)
    job_ids = {j["id"] for j in scheduler.list_jobs()}
    assert "settle_signal_outcomes" in job_ids

    result = asyncio.run(job())
    assert isinstance(result, dict)
    assert "rows_inserted" in result or result.get("status") == "error"
