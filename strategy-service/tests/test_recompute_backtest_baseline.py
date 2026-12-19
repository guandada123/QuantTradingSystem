"""5-6：历史回测批量重算脚本测试（离线合成数据，无 DB/网络）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

_SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import recompute_backtest_baseline as rbb  # noqa: E402


def _bars_from_lcg(n: int = 90, seed: int = 12345, start_date: str = "20240102") -> list[dict]:
    from datetime import date, timedelta

    d = date.fromisoformat(f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}")
    dates: list[str] = []
    while len(dates) < n:
        if d.weekday() < 5:
            dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    x, px = seed, 10000
    out: list[dict] = []
    for i in range(n):
        x = (1103515245 * x + 12345) % 2147483648
        pct = (x % 61 - 30) / 1000.0
        px = max(500, int(px * (1 + pct)))
        o = px
        c = max(100, int(px * (1 + ((x // 61) % 41 - 20) / 1000.0)))
        out.append(
            {
                "trade_date": dates[i],
                "open": o / 100,
                "high": max(o, c) / 100 + 0.1,
                "low": min(o, c) / 100 - 0.1,
                "close": c / 100,
                "vol": 1_000_000 + (x % 500_000),
                "amount": 0.0,
            }
        )
    return out


def test_normalize_and_slice_bars():
    bars = [
        {
            "trade_date": "2024-01-03",
            "open": 10,
            "high": 11,
            "low": 9,
            "close": 10.5,
            "volume": 100,
            "amount": 1000,
        },
        {"trade_date": "20240102", "open": 9, "high": 10, "low": 8, "close": 9.5, "vol": 90},
        {"trade_date": "20240103", "open": 10, "high": 11, "low": 9, "close": 10.6, "vol": 120},
        {"bad": "row"},
        {"trade_date": "not-a-date", "close": 1},
    ]
    norm = rbb.normalize_bars(bars)
    assert [b["trade_date"] for b in norm] == ["20240102", "20240103"]
    # 后者覆盖前者 + volume 映射为 vol
    assert norm[1]["close"] == 10.6
    assert norm[1]["vol"] == 120
    assert norm[0]["vol"] == 90
    assert norm[0]["amount"] == 0.0

    sliced = rbb.slice_bars(bars, "20240103", "20240104")
    assert [b["trade_date"] for b in sliced] == ["20240103"]
    assert rbb.slice_bars(None, "20240101", "20241231") == []


def test_load_bars_from_json_dict_and_list(tmp_path):
    bars = _bars_from_lcg(5)
    p_dict = tmp_path / "dict.json"
    p_dict.write_text(json.dumps({"000001.SZ": bars}), encoding="utf-8")
    loaded = rbb.load_bars_from_json(p_dict)
    assert len(loaded["000001.SZ"]) == 5

    p_list = tmp_path / "list.json"
    rows = [dict(b, ts_code="600519.SH") for b in bars]
    p_list.write_text(json.dumps(rows), encoding="utf-8")
    loaded_list = rbb.load_bars_from_json(p_list)
    assert len(loaded_list["600519.SH"]) == 5


def test_metrics_from_result_and_jesse_attach():
    fake_result = SimpleNamespace(
        total_return=0.12,
        annual_return=0.08,
        sharpe_ratio=0.9,
        max_drawdown=0.05,
        win_rate=0.6,
        profit_factor=1.8,
        avg_hold_days=4.5,
        total_trades=2,
        winning_trades=1,
        losing_trades=1,
        ledger_reconciliation={"ok": True},
        trades=[
            SimpleNamespace(date="20240301", direction="BUY"),
            SimpleNamespace(date="20240315", direction="SELL"),
        ],
    )
    metrics = rbb.metrics_from_result(fake_result)
    assert metrics["total_trades"] == 2
    assert metrics["trade_dates"] == ["20240301", "20240315"]
    assert metrics["first_trade_date"] == "20240301"
    assert metrics["last_trade_date"] == "20240315"
    assert metrics["ledger_ok"] is True
    enriched = rbb.attach_jesse_score(metrics)
    assert enriched["jesse_score"] is not None
    assert 0.0 <= float(enriched["jesse_score"]) <= 100.0

    old_style = SimpleNamespace(
        total_return=0.01,
        annual_return=0.01,
        sharpe_ratio=0.1,
        max_drawdown=0.02,
        win_rate=0.0,
        profit_factor=0.0,
        avg_hold_days=0.0,
        total_trades=0,
        winning_trades=0,
        losing_trades=0,
        trades=[],
    )
    m_old = rbb.metrics_from_result(old_style)
    assert m_old["ledger_ok"] is None
    assert m_old["first_trade_date"] is None
    # 0 + 0 + 0 + 25*(1-0.02/0.25)=23；收益分 35*(0.01/0.30)=1.1667 → 24.17
    assert rbb.attach_jesse_score(m_old)["jesse_score"] == 24.17


def test_classify_cell_change_rules():
    shifted_legacy = {
        "total_trades": 2,
        "total_return": -0.01,
        "trade_dates": ["20240301", "20240315"],
    }
    shifted_current = {
        "total_trades": 2,
        "total_return": -0.005,
        "trade_dates": ["20240304", "20240318"],
    }
    notes = rbb.classify_cell_change(shifted_legacy, shifted_current)
    assert any("整体后移" in n for n in notes)
    assert any("总收益差" in n for n in notes)

    diff_count_current = {
        "total_trades": 3,
        "total_return": 0.02,
        "trade_dates": ["20240304", "20240318", "20240401"],
    }
    notes2 = rbb.classify_cell_change(shifted_legacy, diff_count_current)
    assert any("成交笔数 2 → 3" in n for n in notes2)

    empty = {"total_trades": 0, "total_return": 0.0, "trade_dates": []}
    assert any("均无成交" in n for n in rbb.classify_cell_change(empty, empty))
    assert rbb.classify_cell_change(None, shifted_current) == ["旧引擎结果缺失/出错，无法对比"]
    assert rbb.classify_cell_change(shifted_legacy, {"error": "boom"}) == [
        "当前引擎结果缺失/出错，无法对比"
    ]


def test_build_report_structure_and_summary():
    bars_by_code = {"AAA.SZ": _bars_from_lcg(30), "BBB.SZ": []}
    current = {
        "AAA.SZ|ma-cross": {
            "total_return": -0.005,
            "sharpe_ratio": 0.1,
            "max_drawdown": 0.03,
            "win_rate": 0.5,
            "profit_factor": 1.1,
            "total_trades": 2,
            "trade_dates": ["20240304", "20240318"],
            "first_trade_date": "20240304",
            "last_trade_date": "20240318",
            "jesse_score": 40.0,
        },
        "AAA.SZ|rsi": {"error": "boom"},
        "BBB.SZ|ma-cross": {"error": "no_data"},
        "BBB.SZ|rsi": {"error": "no_data"},
    }
    legacy_runs = [
        {
            "rev": "oldrev",
            "sha": "deadbeef",
            "error": None,
            "results": {
                "AAA.SZ|ma-cross": {
                    "total_return": -0.01,
                    "sharpe_ratio": 0.05,
                    "max_drawdown": 0.04,
                    "win_rate": 0.5,
                    "profit_factor": 1.0,
                    "total_trades": 2,
                    "trade_dates": ["20240301", "20240315"],
                },
                "AAA.SZ|rsi": {"error": "legacy boom"},
            },
        }
    ]
    report = rbb.build_report(
        bars_by_code=bars_by_code,
        ts_codes=["AAA.SZ", "BBB.SZ"],
        strategies=["ma-cross", "rsi"],
        start_date="20240101",
        end_date="20241231",
        initial_cash=100000.0,
        current_results=current,
        legacy_runs=legacy_runs,
        data_source="test",
        generated_at="2026-12-19T00:00:00Z",
    )
    assert report["engine_semantics_version"] == "2.1"
    assert report["summary"]["n_cells"] == 4
    assert report["summary"]["n_cells_with_data"] == 2
    assert report["summary"]["n_cells_without_data"] == 2
    assert report["summary"]["n_cells_with_trades_current"] == 1
    item = report["items"][0]
    assert item["ts_code"] == "AAA.SZ" and item["strategy"] == "ma-cross"
    assert item["deltas"]["oldrev"]["total_return"] == 0.005
    assert item["deltas"]["oldrev"]["total_trades"] == 0
    assert item["legacy"]["oldrev"]["sha"] == "deadbeef"
    assert any("整体后移" in n for n in item["explanation"]["oldrev"])
    comp = report["summary"]["comparisons"]["oldrev"]
    assert comp["n_cells_compared"] == 1
    assert comp["n_changed_total_return"] == 1
    assert comp["by_strategy"]["ma-cross"]["mean_total_return_delta"] == 0.005
    no_data = [it for it in report["items"] if it["ts_code"] == "BBB.SZ"]
    assert all(it["data_available"] is False for it in no_data)
    assert all(it["current"] == {"error": "no_data"} for it in no_data)
    assert report["limitations"]

    md = rbb.format_markdown(report)
    assert "回测重算对比（2.1）" in md
    assert "AAA.SZ" in md
    assert "无数据" in md
    assert "对比汇总（旧 rev=oldrev → 当前 2.1）" in md


def test_legacy_worker_protocol_with_fake_legacy_tree(tmp_path):
    """子进程 worker 应只从 --legacy-dir 导入旧 services，并输出指标 JSON。"""
    legacy_dir = tmp_path / "legacy" / "strategy-service"
    pkg = legacy_dir / "services" / "backtest_engine_v2"
    pkg.mkdir(parents=True)
    (legacy_dir / "services" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__init__.py").write_text(
        """
class _Result:
    total_return = 0.5
    annual_return = 0.5
    sharpe_ratio = 1.0
    max_drawdown = 0.1
    win_rate = 0.5
    profit_factor = 1.5
    avg_hold_days = 3.0
    total_trades = 2
    winning_trades = 1
    losing_trades = 1
    trades = []
    ledger_reconciliation = {}


class BacktestConfig:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class EnhancedBacktestEngine:
    def __init__(self, config):
        self.config = config

    def run(self, data=None, benchmark_data=None, strategy_params=None):
        assert strategy_params == {"ma-cross": {}}
        return _Result()
""",
        encoding="utf-8",
    )
    in_path = tmp_path / "jobs.json"
    out_path = tmp_path / "results.json"
    in_path.write_text(
        json.dumps(
            {
                "defaults": {
                    "start_date": "20240101",
                    "end_date": "20241231",
                    "initial_cash": 100000.0,
                },
                "jobs": [
                    {
                        "key": "AAA.SZ|ma-cross",
                        "ts_code": "AAA.SZ",
                        "strategy": "ma-cross",
                        "bars": _bars_from_lcg(5),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [
            sys.executable,
            str(rbb._SCRIPT_PATH),
            rbb._LEGACY_WORKER_FLAG,
            "--legacy-dir",
            str(legacy_dir),
            "--input",
            str(in_path),
            "--output",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(legacy_dir),
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    results = json.loads(out_path.read_text(encoding="utf-8"))
    assert results["AAA.SZ|ma-cross"]["total_return"] == 0.5
    assert results["AAA.SZ|ma-cross"]["total_trades"] == 2
    assert results["AAA.SZ|ma-cross"]["ledger_ok"] is None


def test_cli_offline_baseline_smoke(tmp_path):
    bars = _bars_from_lcg(100)
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps({"AAA.SZ": bars}), encoding="utf-8")
    out_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
    rc = rbb.main(
        [
            "--bars-json",
            str(bars_path),
            "--ts-codes",
            "AAA.SZ",
            "--strategies",
            "ma-cross",
            "--start-date",
            "20240101",
            "--end-date",
            "20241231",
            "--output",
            str(out_path),
            "--markdown-output",
            str(md_path),
        ]
    )
    assert rc == 0
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["legacy_revs"] == []
    assert report["summary"]["n_cells"] == 1
    assert report["summary"]["n_cells_with_data"] == 1
    assert report["items"][0]["current"]["ledger_ok"] is True
    assert "jesse_score" in report["items"][0]["current"]
    assert "回测重算对比（2.1）" in md_path.read_text(encoding="utf-8")


def test_script_is_read_only_no_write_sql():
    src = rbb._SCRIPT_PATH.read_text(encoding="utf-8")
    assert "SELECT ts_code, trade_date" in src
    for token in ("INSERT INTO", "UPDATE backtest", "DELETE FROM", ".commit("):
        assert token not in src
