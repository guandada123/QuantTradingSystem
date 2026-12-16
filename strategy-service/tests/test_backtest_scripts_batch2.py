"""第二批回测脚本路径/日期边界回归测试。

覆盖 bt_report / bt_combo_report / bt_vbm_quick / bt_wf_sparsity_analysis /
kdj_param_sensitivity：去除 /app 硬编码路径与固定过期日期，输出目录可由
BT_OUTPUT_DIR 覆盖（容器内默认仍为 /app/output）。
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
SERVICE_DIR = SCRIPTS_DIR.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"batch2_{name}", SCRIPTS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "name",
    [
        "bt_report",
        "bt_combo_report",
        "bt_vbm_quick",
        "bt_wf_sparsity_analysis",
        "kdj_param_sensitivity",
    ],
)
def test_no_hardcoded_app_or_stale_dates(name):
    src = (SCRIPTS_DIR / f"{name}.py").read_text(encoding="utf-8")
    assert '"/app' not in src
    assert "'/app" not in src
    for stale in ("20250601", "20260617", "2025-01-01", "2026-08-03", "2026-08-04"):
        assert stale not in src, f"{name} 仍含过期日期字面量 {stale}"
    assert "default_date_range" in src


@pytest.mark.parametrize("name", ["bt_report", "bt_combo_report"])
def test_compact_date_scripts_defaults_and_output_dir(name, monkeypatch, tmp_path):
    mod = _load(name)
    assert mod.default_date_range(date(2026, 12, 16)) == ("20251216", "20261216")
    monkeypatch.delenv("BT_OUTPUT_DIR", raising=False)
    assert mod.default_output_dir() == SERVICE_DIR / "output"
    monkeypatch.setenv("BT_OUTPUT_DIR", str(tmp_path))
    assert mod.default_output_dir() == tmp_path


@pytest.mark.parametrize("name", ["bt_wf_sparsity_analysis", "kdj_param_sensitivity"])
def test_dashed_date_scripts_defaults(name):
    mod = _load(name)
    assert mod.default_date_range(date(2026, 12, 16)) == ("2025-12-16", "2026-12-16")
