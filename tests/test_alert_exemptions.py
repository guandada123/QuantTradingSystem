"""scripts/generate_alerts.py 标的豁免解析 fail-closed 回归测试（不依赖 psycopg2/数据库）。"""

import importlib.util
import json
import sys
import types
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "generate_alerts.py"


def _load_module(monkeypatch, tmp_path, payload="__missing__"):
    fake = types.ModuleType("psycopg2")
    fake.extensions = types.SimpleNamespace(
        make_dsn=lambda **kwargs: " ".join(f"{k}={v}" for k, v in kwargs.items())
    )
    monkeypatch.setitem(sys.modules, "psycopg2", fake)
    spec = importlib.util.spec_from_file_location("generate_alerts_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.EXEMPTION_FILE = tmp_path / "alert_exemptions.json"
    if payload != "__missing__":
        mod.EXEMPTION_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return mod


def test_active_exemption_includes_expiry_day(monkeypatch, tmp_path):
    mod = _load_module(
        monkeypatch,
        tmp_path,
        {"exemptions": [{"rule_id": 3, "ts_code": "600584.SH", "expires_on": "2026-12-31"}]},
    )
    assert mod.load_exemptions(date(2026, 12, 16)) == {3: {"600584": "2026-12-31"}}
    assert mod.load_exemptions(date(2026, 12, 31)) == {3: {"600584": "2026-12-31"}}
    assert mod.load_exemptions(date(2027, 1, 1)) == {}


def test_invalid_calendar_dates_are_rejected(monkeypatch, tmp_path):
    mod = _load_module(monkeypatch, tmp_path, {"exemptions": []})
    for bad in ("2026-13-01", "2026-02-30", "2026-1-31", "not-a-date", "20261231", ""):
        assert mod._parse_expiry({"expires_on": bad}) == "", f"应拒绝非法到期日: {bad!r}"


def test_malformed_top_level_and_items_fail_closed(monkeypatch, tmp_path):
    payloads = [
        [],
        "oops",
        {"exemptions": {"a": 1}},
        {"exemptions": [None, "bad", {"rule_id": "x"}, {"rule_id": 3, "ts_code": "600584"}]},
    ]
    for payload in payloads:
        mod = _load_module(monkeypatch, tmp_path, payload)
        assert mod.load_exemptions(date(2026, 12, 16)) == {}, f"坏配置不应抛错或放行: {payload!r}"


def test_missing_file_returns_empty(monkeypatch, tmp_path):
    mod = _load_module(monkeypatch, tmp_path)
    assert mod.load_exemptions(date(2026, 12, 16)) == {}
