"""live_pipeline「优化池补充」回归测试（2026-12-21）：参数缓存必须按模块属性读取。

缺陷：`from services.param_grids import _STOCK_PARAMS_CACHE` 在 import 时绑定到 None，
`_ensure_stock_params_loaded()` 重新赋值模块全局后本地变量仍是 None → 优化池永远补 0 只。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from services import paper_trader


def _load_live_module():
    module_path = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
    spec = importlib.util.spec_from_file_location("live_pipeline_optpool_test", module_path)
    live = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(live)
    return live


def test_live_pipeline_fallback_adds_optimized_pool_stocks(tmp_path, monkeypatch):
    from services import evidence_ledger as evidence_mod
    from services import param_grids
    from services import signal_ledger as ledger_mod

    live = _load_live_module()
    snapshot = {
        "portfolio": {"cash": 1000.0, "positions": {}},
        "watchlist": [],
        "sources": {
            "portfolio": {"status": "empty", "freshness": "fresh", "age_seconds": 5},
            "watchlist": {"status": "healthy", "freshness": "fresh", "age_seconds": 5},
        },
    }
    monkeypatch.setattr(live, "read_claw_snapshot", lambda read_watchlist=True: snapshot)
    monkeypatch.setattr(
        param_grids,
        "_STOCK_PARAMS_CACHE",
        {
            "vwm:000001.SZ": {},
            "vwm:000002.SZ": {},
            "bollinger:000003.SZ": {},
        },
    )
    monkeypatch.setattr(param_grids, "_ensure_stock_params_loaded", lambda: None)
    monkeypatch.setattr(
        live,
        "fetch_realtime_quotes",
        lambda stocks: {
            s["ts_code"]: {"current_price": 10.0, "source_timestamp": "2026-12-21T11:00:00"}
            for s in stocks
        },
    )
    monkeypatch.setattr(
        live,
        "fetch_history",
        lambda ts_code: [
            {
                "trade_date": "2026-12-18",
                "open": 10.0,
                "high": 10.0,
                "low": 9.0,
                "close": 10.0,
                "vol": 1,
                "amount": 1.0,
            }
        ],
    )
    monkeypatch.setattr(
        live,
        "compute_signals",
        lambda ts, hist, rt: {
            "combo": {"signal": 0, "latest_buy": 0, "latest_sell": 0},
            "vwm": {"signal": 0},
            "bbr": {"signal": 0},
            "realtime": rt,
        },
    )
    monkeypatch.setattr(
        ledger_mod,
        "persist_report_signals",
        lambda report: {"status": "ok", "inserted": 0, "skipped": 0, "run_id": "r"},
    )
    monkeypatch.setattr(
        evidence_mod,
        "persist_report_evidence",
        lambda report: {"status": "ok", "inserted": 0, "skipped": 0},
    )
    monkeypatch.setattr(paper_trader, "is_paper_trading_enabled", lambda env=None: False)
    out = tmp_path / "sig.json"
    monkeypatch.setattr(
        "sys.argv", ["live_pipeline.py", "--universe", "auto", "--output", str(out)]
    )
    assert live.main() == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    codes = sorted(entry["ts_code"] for entry in report["all"])
    assert codes == ["000001.SZ", "000002.SZ"]
    assert report["summary"]["total_stocks"] == 2
