"""剩余低优先级审计项回归测试。

覆盖：老脚本去 /app 与过期日期、去硬编码数据库密码、订单页累计盈亏标签口径。
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = REPO / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"cleanup_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fetch_data_has_no_hardcoded_app_password_or_stale_dates():
    src = (REPO / "scripts/fetch_data.py").read_text(encoding="utf-8")
    assert "/app" not in src
    assert "quant_pass" not in src
    assert "20250101" not in src
    assert "20251231" not in src
    assert "default_date_range" in src
    assert "DATABASE_URL" in src
    assert "TUSHARE_TOKEN" in src


@pytest.mark.parametrize(
    "name",
    ["vpb_exit_comparison", "vpb_final_recommendation", "vpb_optimized_verification"],
)
def test_vpb_scripts_use_dynamic_date_range(name):
    src = (REPO / "scripts" / f"{name}.py").read_text(encoding="utf-8")
    for stale in ("2025-01-01", "2026-06-13"):
        assert stale not in src, f"{name} 仍含固定日期 {stale}"
    mod = _load_script(name)
    assert mod.default_date_range() == mod.DATE_RANGE
    assert mod.default_date_range(date(2026, 12, 17)) == ("2025-12-17", "2026-12-17")


def test_multi_strategy_backtest_uses_dynamic_date_range():
    src = (REPO / "scripts/multi_strategy_backtest.py").read_text(encoding="utf-8")
    assert "2025-01-01" not in src
    assert "2026-06-13" not in src
    mod = _load_script("multi_strategy_backtest")
    assert mod.default_date_range(date(2026, 12, 17)) == ("2025-12-17", "2026-12-17")
    assert mod.TEST_CONFIG["start_date"] == mod.default_date_range()[0]
    assert mod.TEST_CONFIG["end_date"] == mod.default_date_range()[1]


def test_orders_summary_label_matches_cumulative_pnl_semantics():
    for rel in ("dashboard/orders.html", "dashboard/app.spa.js", "dashboard/dist/app.spa.js"):
        src = (REPO / rel).read_text(encoding="utf-8")
        assert "累计盈亏" in src, rel
        assert "今日盈亏" not in src, rel
