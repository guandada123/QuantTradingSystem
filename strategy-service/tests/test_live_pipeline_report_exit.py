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
    monkeypatch.setattr("sys.argv", ["live_pipeline.py", "--output", str(out)])
    assert live.main() == 1
    assert not out.exists()


def test_main_no_valid_signals_returns_2_without_output(tmp_path, monkeypatch):
    _clear_param_cache(monkeypatch)
    monkeypatch.setattr(live, "read_claw_snapshot", lambda read_watchlist=True: SNAPSHOT)
    monkeypatch.setattr(live, "build_stock_list", lambda snapshot: [_stock("000001.SZ")])
    monkeypatch.setattr(live, "fetch_realtime_quotes", lambda stocks: {})
    monkeypatch.setattr(live, "fetch_history", lambda ts_code: [])
    out = tmp_path / "sig.json"
    monkeypatch.setattr("sys.argv", ["live_pipeline.py", "--output", str(out)])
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
    monkeypatch.setattr("sys.argv", ["live_pipeline.py", "--output", str(out)])
    assert live.main() == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    s = report["summary"]
    assert s["total_stocks"] == 2
    assert s["valid_signals"] == 1
    assert s["no_data_signals"] == 1
    assert s["buy_signals"] == 1
    assert s["hold_signals"] == 0
    assert [x["ts_code"] for x in report["all"]] == ["000001.SZ"]
