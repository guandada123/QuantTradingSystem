"""科技股全策略回测脚本回归测试（不依赖运行中的服务）。

覆盖 2026-12-16 审计修复：
  1. 写死的过期日期 2026-06-18 → 默认区间改为相对当日动态生成 + CLI 可覆盖
  2. 输出目录 /tmp/quant_reports 未 mkdir 直接写文件 → 补 mkdir，目录由 --output-dir 控制
  3. HTML 报告 config["stocks"] 是 dict 列表却被按 3 元组解包 → 个股卡片全部渲染成
     name/sector/ts_code 字面量且每格都是"无交易"；同时动态文本统一 html.escape
"""

from __future__ import annotations

import importlib.util
import json
import urllib.request
from datetime import date
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "tech_stock_full_backtest.py"
spec = importlib.util.spec_from_file_location("tech_stock_full_backtest", MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _metrics(**overrides):
    base = {
        "annual_return": 0.12,
        "sharpe_ratio": 1.23,
        "sortino_ratio": 1.0,
        "max_drawdown": -0.05,
        "total_return": 0.2,
        "volatility": 0.1,
        "total_trades": 3,
        "win_rate": 0.6,
        "profit_factor": 1.8,
        "calmar_ratio": 1.2,
    }
    base.update(overrides)
    return base


def _report(stocks=None, matrix=None, error_text="回测失败"):
    stocks = stocks or [{"ts_code": "002371.SZ", "name": "北方华创", "sector": "半导体设备"}]
    if matrix is None:
        matrix = {
            "002371.SZ": {
                "_meta": {"name": "北方华创", "sector": "半导体设备"},
                "ma-cross": _metrics(),
                "vpb": {"error": error_text},
            }
        }
    return {
        "generated_at": "2026-12-16T18:00:00",
        "config": {
            "start_date": "2025-01-01",
            "end_date": "2026-12-16",
            "initial_cash": 1000000.0,
            "benchmark": "000300.SH",
            "stocks": stocks,
            "strategies": ["ma-cross", "vpb"],
        },
        "strategy_cross_rank": [
            {
                "rank": 1,
                "strategy": "ma-cross",
                "avg_sharpe": 1.23,
                "avg_annual_return": 0.12,
                "avg_max_drawdown": -0.05,
                "avg_win_rate": 0.6,
                "avg_profit_factor": 1.8,
                "coverage": "1/1",
            }
        ],
        "matrix": matrix,
    }


def test_default_date_range_is_relative_to_today():
    assert mod.default_date_range(date(2026, 12, 16)) == ("2025-12-16", "2026-12-16")
    # 闰年边界：2024-02-29 向前 365 天
    assert mod.default_date_range(date(2024, 2, 29)) == ("2023-03-01", "2024-02-29")


def test_defaults_are_not_hardcoded_literals():
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert 'START_DATE = "' not in source
    assert 'END_DATE = "' not in source
    assert "2026-06-18" not in source
    assert date.today().isoformat() == mod.END_DATE


def test_run_stock_backtest_sends_given_dates_and_api_base(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"success": True, "data": {}}).encode("utf-8")

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    result = mod.run_stock_backtest(
        "002371.SZ",
        [{"strategy": "ma-cross", "params": {}}],
        start_date="2025-03-01",
        end_date="2026-12-16",
        api_base="http://example.invalid/api/v1/backtest",
    )
    assert result == {"success": True, "data": {}}
    assert captured["url"] == "http://example.invalid/api/v1/backtest/run"
    assert captured["payload"]["start_date"] == "2025-03-01"
    assert captured["payload"]["end_date"] == "2026-12-16"
    assert captured["payload"]["strategies"] == ["ma-cross"]


def test_run_stock_backtest_defaults_use_module_dates(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"success": true}'

    def fake_urlopen(req, timeout=None):
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        captured["url"] = req.full_url
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    mod.run_stock_backtest("002371.SZ", [{"strategy": "ma-cross"}])
    assert captured["payload"]["start_date"] == mod.START_DATE
    assert captured["payload"]["end_date"] == mod.END_DATE
    assert captured["url"] == f"{mod.API_BASE}/run"


def test_html_report_renders_stock_cards_from_dict_stocks(tmp_path):
    path = tmp_path / "report.html"
    mod._generate_html_report(_report(), path)
    html = path.read_text(encoding="utf-8")
    # 回归：修复前 dict 被按 3 元组解包 → 卡片标题变成 name/sector/ts_code 字面量
    assert ">name <" not in html
    assert ">sector<" not in html
    assert '<span class="code">002371.SZ</span>' in html
    assert "北方华创" in html
    # 有交易的策略应渲染指标行，而不是全部退化成"无交易"
    assert "+12.00%" in html
    assert "1.23" in html
    assert "— 无交易 —" not in html
    assert "回测失败" in html


def test_html_report_escapes_dynamic_text(tmp_path):
    stocks = [{"ts_code": "002371.SZ", "name": "<b>北方华创</b>", "sector": "s<1>"}]
    error_text = "<script>alert(1)</script>"
    path = tmp_path / "report.html"
    mod._generate_html_report(_report(stocks=stocks, error_text=error_text), path)
    html = path.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>北方华创</b>" not in html
    assert "&lt;b&gt;北方华创&lt;/b&gt;" in html
    assert "s&lt;1&gt;" in html


def test_main_creates_missing_output_dir_and_writes_reports(tmp_path, monkeypatch):
    out_dir = tmp_path / "nested" / "quant_reports"
    assert not out_dir.exists()

    monkeypatch.setattr(mod, "wait_for_service", lambda url: True)

    def fake_run(ts_code, strategies, start_date=None, end_date=None, api_base=None):
        return {
            "success": True,
            "comparison": [{"strategy": s["strategy"], "metrics": _metrics()} for s in strategies],
        }

    monkeypatch.setattr(mod, "run_stock_backtest", fake_run)
    rc = mod.main(
        [
            "--start",
            "2025-01-01",
            "--end",
            "2026-12-16",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    json_path = out_dir / "tech_stock_full_report.json"
    html_path = out_dir / "tech_stock_full_report.html"
    assert json_path.exists()
    assert html_path.exists()
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["config"]["start_date"] == "2025-01-01"
    assert report["config"]["end_date"] == "2026-12-16"
    html = html_path.read_text(encoding="utf-8")
    assert "2025-01-01 ~ 2026-12-16" in html
    assert "北方华创" in html


def test_main_returns_nonzero_when_service_not_ready(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "wait_for_service", lambda url: False)
    rc = mod.main(["--output-dir", str(tmp_path / "out")])
    assert rc == 1
    assert not (tmp_path / "out").exists()


def test_parse_args_defaults_use_dynamic_range():
    args = mod.parse_args([])
    start, end = mod.default_date_range()
    assert (args.start, args.end) == (start, end)
    assert args.output_dir == str(mod.REPORTS_DIR)
