"""bt_deep_analysis.py 回归测试（不连数据库、不跑真实回测）。

覆盖 2026-12-16 审计修复：
  1. sys.path / 输出目录写死 /app → 改为基于 __file__ 派生 + 环境变量/参数覆盖
  2. 回测区间写死 20250601~20260617 且 HTML 日期徽标写死 → 默认动态区间 + CLI 覆盖 + 模板用实际区间
  3. 可视化模板边界：表格 <td> 嵌套多输出空单元格、死代码占位（Object.entries({}) / boxPlot 假数据）、
     JSON 嵌 <script> 未转义 </、股票数量徽标写死 21（实际 22）
"""

from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

MODULE = Path(__file__).parents[1] / "scripts" / "bt_deep_analysis.py"
spec = importlib.util.spec_from_file_location("bt_deep_analysis_script", MODULE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

STRATEGIES = ["vwm", "bollinger", "combo-vwm-bbr", "adx"]


def _metrics(ret=0.12):
    return {
        "total_return": ret,
        "annual_return": 0.1,
        "sharpe_ratio": 1.2,
        "max_drawdown": -0.05,
        "win_rate": 0.55,
        "profit_factor": 1.6,
        "calmar_ratio": 1.1,
        "sortino_ratio": 1.3,
        "volatility": 0.2,
        "total_trades": 4,
        "winning_trades": 2,
        "losing_trades": 2,
        "avg_hold_days": 5.0,
        "benchmark_return": 0.03,
        "excess_return": 0.09,
    }


def _results_for(code="002049.SZ"):
    sdata = {}
    for strat in STRATEGIES:
        sdata[strat] = _metrics()
        sdata[f"{strat}_equity"] = [{"x": "2025-06-03", "y": 100000.0}]
        sdata[f"{strat}_trades"] = [
            {
                "date": "2025-06-05",
                "direction": "BUY",
                "price": 10.0,
                "quantity": 100,
                "pnl": 12.0,
                "hold_days": 3,
            }
        ]
    return {code: sdata}


class _FakeResult:
    total_return = 0.12
    annual_return = 0.1
    sharpe_ratio = 1.2
    max_drawdown = -0.05
    win_rate = 0.55
    profit_factor = 1.6
    calmar_ratio = 1.1
    sortino_ratio = 1.3
    volatility = 0.2
    total_trades = 4
    winning_trades = 2
    losing_trades = 2
    avg_hold_days = 5.0
    benchmark_return = 0.03
    excess_return = 0.09
    equity_curve: list = []
    trades: list = []


def test_default_date_range_is_relative_to_today():
    assert mod.default_date_range(date(2026, 12, 16)) == ("20251216", "20261216")


def test_normalize_date_accepts_both_formats_and_rejects_invalid():
    assert mod.normalize_date("2026-12-16") == "20261216"
    assert mod.normalize_date("20261216") == "20261216"
    for bad in ("2026-13-40", "202612", "not-a-date"):
        try:
            mod.normalize_date(bad)
        except ValueError:
            continue
        raise AssertionError(f"应拒绝非法日期: {bad}")


def test_no_hardcoded_app_paths_in_source():
    source = MODULE.read_text(encoding="utf-8")
    assert '"/app' not in source
    assert "'/app" not in source
    assert "sys.path.insert(0, str(_SCRIPT_SERVICE_DIR))" in source
    assert "20260617" not in source
    assert "2025-06-01 → 2026-06-17" not in source


def test_default_output_dir_is_relative_and_env_overridable(tmp_path, monkeypatch):
    monkeypatch.delenv("BT_OUTPUT_DIR", raising=False)
    assert mod.default_output_dir() == mod._SCRIPT_SERVICE_DIR / "output"
    monkeypatch.setenv("BT_OUTPUT_DIR", str(tmp_path))
    assert mod.default_output_dir() == tmp_path


def test_json_for_script_escapes_closing_script_tag():
    raw = mod._json_for_script({"name": "</script><script>alert(1)</script>"})
    assert "</script>" not in raw
    assert "<\\/script>" in raw
    assert json.loads(raw)["name"] == "</script><script>alert(1)</script>"


def test_gen_html_uses_dynamic_dates_and_counts(tmp_path):
    out = tmp_path / "report.html"
    mod.gen_html(_results_for(), out, "20250601", "20261216")
    html = out.read_text(encoding="utf-8")
    assert "2025-06-01 → 2026-12-16" in html
    assert "2026-06-17" not in html
    assert "1 只股票" in html
    assert "1只股票平均" in html
    assert "21只" not in html


def test_gen_html_escapes_injected_script_breakout(tmp_path, monkeypatch):
    monkeypatch.setitem(mod.STOCK_NAMES, "002049.SZ", "</script><script>alert(1)</script>")
    results = _results_for()
    results["002049.SZ"]["vwm_trades"][0]["date"] = "</script><img src=x>"
    out = tmp_path / "report.html"
    mod.gen_html(results, out, "20250601", "20261216")
    html = out.read_text(encoding="utf-8")
    assert "</script><script>alert(1)</script>" not in html
    assert "</script><img src=x>" not in html
    assert "<\\/script>" in html


def test_gen_html_template_has_no_nested_td_or_dead_placeholders(tmp_path):
    out = tmp_path / "report.html"
    mod.gen_html(_results_for(), out, "20250601", "20261216")
    html = out.read_text(encoding="utf-8")
    # 回归：旧模板把 '<td style=...>' 前缀拼在 getCell 返回的完整 <td> 外，导致行内多 4 个空单元格
    assert "'<td style=\"border-right:1px solid var(--border)\">'+getCell" not in html
    assert "getCell(0,'mdd',true)" in html
    # 回归：死代码占位与假 boxPlot 数据
    assert "Object.entries({})" not in html
    assert "q1:0,median:0" not in html


def test_run_all_passes_dates_to_run_bt(monkeypatch):
    calls = []

    def fake_run_bt(ts_code, strategy, start=None, end=None):
        calls.append((ts_code, strategy, start, end))
        return _FakeResult()

    monkeypatch.setattr(mod, "run_bt", fake_run_bt)
    results = mod.run_all("20250101", "20261216")
    assert len(calls) == len(mod.TS_CODES) * 4
    assert all(c[2:] == ("20250101", "20261216") for c in calls)
    assert set(results) == set(mod.TS_CODES)
    assert results["002049.SZ"]["vwm"]["total_return"] == 0.12


def test_industry_map_covers_every_stock_exactly_once():
    seen = [code for codes in mod.INDUSTRY_MAP.values() for code in codes]
    assert len(seen) == len(set(seen)), "同一股票不应出现在多个行业"
    assert set(seen) == set(mod.STOCK_NAMES)


def test_main_writes_outputs_to_given_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "run_all", lambda start=None, end=None: _results_for())
    out_dir = tmp_path / "nested" / "out"
    rc = mod.main(
        [
            "--start",
            "2025-06-01",
            "--end",
            "2026-12-16",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    raw = json.loads((out_dir / "bt_deep_analysis_raw.json").read_text(encoding="utf-8"))
    assert "002049.SZ" in raw
    html = (out_dir / "bt_deep_analysis.html").read_text(encoding="utf-8")
    assert "2025-06-01 → 2026-12-16" in html


def test_parse_args_defaults_are_today_based():
    args = mod.parse_args([])
    start, end = mod.default_date_range()
    assert (args.start, args.end) == (start, end)
    assert args.output_dir is None
