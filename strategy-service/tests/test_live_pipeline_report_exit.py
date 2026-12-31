"""live_pipeline 报告准确性与退出码回归测试（不连库、不联网）。

覆盖 2026-12-16 审计修复：
  1. 无历史数据/error 信号原先被 summary.hold_signals 当作 HOLD 计数，
     watchlist_only 也会把 error 标的算进去 → 现在计入 no_data_signals 并排除
  2. main 原先恒 exit 0 且照写输出/同步共享卷 → 股票列表为空 exit 1、
     全部无有效信号 exit 2（不写输出不发布，Claw 侧 realtime_pipeline.sh 据此失败回退）
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

MODULE = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
spec = importlib.util.spec_from_file_location("live_pipeline_report_exit", MODULE)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)

SNAPSHOT = {
    "portfolio": {"cash": 1000.0, "positions": {}},
    "watchlist": [],
    "sources": {"portfolio": {"status": "healthy"}, "watchlist": {"status": "healthy"}},
}


def _stock(code: str, source: str = "portfolio") -> dict:
    return {"ts_code": code, "name": code, "source": source}


def _valid_combo(signal: int) -> dict:
    return {
        "combo": {"signal": signal, "latest_buy": 0, "latest_sell": 0},
        "vwm": {},
        "bbr": {},
        "realtime": {},
    }


def _live_combo(
    signal: int, price: float = 10.0, as_of: str | None = "2026-12-18T10:00:00"
) -> dict:
    payload = _valid_combo(signal)
    payload["realtime"] = {"current_price": price, "source_timestamp": as_of}
    return payload


FRESH_SNAPSHOT = {
    "portfolio": {"cash": 1000.0, "positions": {}},
    "watchlist": [],
    "sources": {
        "portfolio": {"status": "healthy", "freshness": "fresh", "age_seconds": 5},
        "watchlist": {"status": "healthy", "freshness": "fresh", "age_seconds": 5},
    },
}


def _clear_param_cache(monkeypatch) -> None:
    from services import param_grids

    monkeypatch.setattr(param_grids, "_STOCK_PARAMS_CACHE", {})
    monkeypatch.setattr(param_grids, "_ensure_stock_params_loaded", lambda: None)


def test_generate_report_excludes_error_and_missing_from_hold_and_watchlist():
    stocks = [
        _stock("000001.SZ"),
        _stock("000002.SZ"),
        _stock("000003.SZ", "watchlist"),
        _stock("000004.SZ"),
    ]
    signals = {
        "000001.SZ": _valid_combo(0),
        "000002.SZ": {"error": "无历史数据"},
        "000003.SZ": _valid_combo(-1),
    }
    report = live.generate_report(stocks, signals, SNAPSHOT)
    s = report["summary"]
    assert s["total_stocks"] == 4
    assert s["valid_signals"] == 2
    assert s["no_data_signals"] == 2
    assert (s["buy_signals"], s["sell_signals"], s["hold_signals"]) == (0, 1, 1)
    assert [x["ts_code"] for x in report["all"]] == ["000001.SZ", "000003.SZ"]
    assert [x["ts_code"] for x in report["watchlist_only"]] == ["000003.SZ"]
    assert report["sell"][0]["ts_code"] == "000003.SZ"


def test_main_empty_stocks_returns_1_without_output(tmp_path, monkeypatch):
    _clear_param_cache(monkeypatch)
    monkeypatch.setattr(live, "read_claw_snapshot", lambda read_watchlist=True: SNAPSHOT)
    monkeypatch.setattr(live, "build_stock_list", lambda snapshot: [])
    out = tmp_path / "sig.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 1
    assert not out.exists()


def test_main_no_valid_signals_returns_2_without_output(tmp_path, monkeypatch):
    _clear_param_cache(monkeypatch)
    monkeypatch.setattr(live, "read_claw_snapshot", lambda read_watchlist=True: SNAPSHOT)
    monkeypatch.setattr(live, "build_stock_list", lambda snapshot: [_stock("000001.SZ")])
    monkeypatch.setattr(live, "fetch_realtime_quotes", lambda stocks: {})
    monkeypatch.setattr(live, "fetch_history", lambda ts_code: [])
    out = tmp_path / "sig.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 2
    assert not out.exists()


def test_main_partial_valid_signals_returns_0_and_counts_no_data(tmp_path, monkeypatch):
    _clear_param_cache(monkeypatch)
    monkeypatch.setattr(live, "read_claw_snapshot", lambda read_watchlist=True: SNAPSHOT)
    monkeypatch.setattr(
        live,
        "build_stock_list",
        lambda snapshot: [_stock("000001.SZ"), _stock("000002.SZ")],
    )
    monkeypatch.setattr(live, "fetch_realtime_quotes", lambda stocks: {})
    monkeypatch.setattr(
        live,
        "fetch_history",
        lambda ts_code: [{"trade_date": "2026-12-15"}] if ts_code == "000001.SZ" else [],
    )
    monkeypatch.setattr(live, "compute_signals", lambda ts, hist, rt: _valid_combo(1))
    out = tmp_path / "nested" / "sig.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    s = report["summary"]
    assert s["total_stocks"] == 2
    assert s["valid_signals"] == 1
    assert s["no_data_signals"] == 1
    assert s["buy_signals"] == 1
    assert s["hold_signals"] == 0
    assert [x["ts_code"] for x in report["all"]] == ["000001.SZ"]
    # A4：退出码与计数语义不变，但空 realtime 的 BUY 必须显式标为不可执行
    assert report["buy"][0]["executable"] is False
    assert report["buy"][0]["signal_status"] == "invalid"
    assert s["realtime_missing"] == 2
    assert s["realtime_quotes"] == 0
    assert report["realtime_status"] == "missing"
    assert report["as_of"] is None


# ── A4：实时行情新鲜度 / 可执行性 / 覆盖率 / 源时间戳 ──


def test_generate_report_flags_empty_realtime_invalid_and_live_quote_executable():
    stocks = [_stock("000001.SZ"), _stock("000003.SZ", "watchlist")]
    signals = {"000001.SZ": _valid_combo(1), "000003.SZ": _live_combo(-1)}
    report = live.generate_report(stocks, signals, FRESH_SNAPSHOT)
    buy, sell = report["buy"][0], report["sell"][0]
    assert (buy["signal_status"], buy["executable"], buy["invalid_reasons"]) == (
        "invalid",
        False,
        ["realtime_missing"],
    )
    assert buy["as_of"] is None
    assert (sell["signal_status"], sell["executable"], sell["invalid_reasons"]) == (
        "valid",
        True,
        [],
    )
    assert sell["as_of"] == "2026-12-18T10:00:00"
    s = report["summary"]
    assert (s["buy_signals"], s["sell_signals"], s["hold_signals"]) == (1, 1, 0)
    assert (s["realtime_quotes"], s["realtime_missing"]) == (1, 1)
    assert s["realtime_coverage"] == 0.5
    assert (s["executable_signals"], s["unexecutable_signals"], s["invalid_signals"]) == (1, 1, 1)
    assert report["realtime_status"] == "partial"
    assert report["realtime_missing_codes"] == ["000001.SZ"]
    assert report["as_of"] == "2026-12-18T10:00:00"
    assert any("000001.SZ" in w for w in report["warnings"])
    assert [x["executable"] for x in report["all"]] == [False, True]
    assert report["all"][0]["signal_status"] == "invalid"
    assert report["watchlist_only"][0]["executable"] is True


def test_generate_report_marks_stale_watchlist_signal_unexecutable():
    snapshot = {
        "portfolio": {"cash": 0.0, "positions": {}},
        "watchlist": [],
        "sources": {
            "portfolio": {"status": "healthy", "freshness": "fresh", "age_seconds": 10},
            "watchlist": {"status": "healthy", "freshness": "stale", "age_seconds": 10_616_219},
        },
    }
    stocks = [_stock("000001.SZ"), _stock("002338.SZ", "watchlist")]
    signals = {"000001.SZ": _live_combo(0), "002338.SZ": _live_combo(1)}
    report = live.generate_report(stocks, signals, snapshot)
    by_code = {e["ts_code"]: e for e in report["all"]}
    assert by_code["000001.SZ"]["executable"] is True
    stale = report["buy"][0]
    assert stale["ts_code"] == "002338.SZ"
    assert stale["signal_status"] == "valid"
    assert stale["executable"] is False
    assert stale["invalid_reasons"] == ["source_stale"]
    s = report["summary"]
    assert (s["executable_signals"], s["unexecutable_signals"]) == (1, 1)
    assert s["invalid_signals"] == 0
    assert report["realtime_status"] == "ok"
    assert report["as_of"] == "2026-12-18T10:00:00"
    assert any("watchlist" in w and "stale" in w for w in report["warnings"])
    # 既有键名与计数不变（Claw realtime_pipeline.sh 仍按旧键读取）
    assert (s["buy_signals"], s["sell_signals"], s["hold_signals"]) == (1, 0, 1)
    assert stale["combo_signal"] == "BUY" and stale["combo_confidence"] == 1


def test_generate_report_live_quote_without_source_timestamp_not_executable():
    stocks = [_stock("000001.SZ")]
    signals = {"000001.SZ": _live_combo(1, as_of=None)}
    report = live.generate_report(stocks, signals, FRESH_SNAPSHOT)
    entry = report["buy"][0]
    assert entry["signal_status"] == "valid"
    assert entry["executable"] is False
    assert entry["invalid_reasons"] == ["source_timestamp_missing"]
    assert entry["as_of"] is None
    assert report["as_of"] is None
    assert report["summary"]["realtime_quotes"] == 1


def test_generate_report_realtime_coverage_only_counts_requested_codes():
    stocks = [_stock("000001.SZ"), _stock("000002.SZ")]
    signals = {"000001.SZ": _live_combo(0)}
    quotes = {
        "000001.SZ": {"current_price": 10.0, "source_timestamp": "2026-12-18T10:00:00"},
        "999999.SH": {"current_price": 20.0, "source_timestamp": "2026-12-18T11:00:00"},
        "000002.SZ": {"current_price": 0, "source_timestamp": "2026-12-18T11:00:00"},
    }
    report = live.generate_report(stocks, signals, FRESH_SNAPSHOT, quotes=quotes)
    s = report["summary"]
    assert (s["realtime_quotes"], s["realtime_missing"]) == (1, 1)
    assert s["realtime_coverage"] == 0.5
    assert report["realtime_missing_codes"] == ["000002.SZ"]
    assert report["as_of"] == "2026-12-18T10:00:00"
    assert report["realtime_status"] == "partial"


def test_generate_report_warns_about_legacy_stock_params():
    report = live.generate_report(
        [_stock("000001.SZ")], {"000001.SZ": _live_combo(0)}, FRESH_SNAPSHOT
    )
    assert any("legacy_unverified" in w and "stock_vwm_params" in w for w in report["warnings"])
