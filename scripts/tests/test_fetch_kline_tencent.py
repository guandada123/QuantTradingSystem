"""fetch_kline_tencent 回归测试：全部/部分失败必须返回非零退出码。

不连数据库：monkeypatch fetch_kline_tencent / insert_kline，只验证 main 的退出码语义。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "fetch_kline_tencent.py"
spec = importlib.util.spec_from_file_location("fetch_kline_tencent", MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

RECORD = [["2026-12-15", 10.0, 10.5, 10.8, 9.9, 1000]]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)


def test_main_success_returns_zero(monkeypatch):
    monkeypatch.setattr(mod, "fetch_kline_tencent", lambda code, days: RECORD)
    monkeypatch.setattr(mod, "insert_kline", lambda code, records, refresh=False: (1, 0, 0))
    assert mod.main(["--stocks", "000001.SZ,600519.SH", "--days", "1"]) == 0


def test_main_all_stocks_failed_returns_one(monkeypatch):
    monkeypatch.setattr(mod, "fetch_kline_tencent", lambda code, days: [])
    monkeypatch.setattr(mod, "insert_kline", lambda *a, **k: (0, 0, 0))
    assert mod.main(["--stocks", "000001.SZ,600519.SH"]) == 1


def test_main_partial_failure_returns_two(monkeypatch):
    def fake_fetch(code, days):
        return [] if code == "000001.SZ" else RECORD

    monkeypatch.setattr(mod, "fetch_kline_tencent", fake_fetch)
    monkeypatch.setattr(mod, "insert_kline", lambda *a, **k: (1, 0, 0))
    assert mod.main(["--stocks", "000001.SZ,600519.SH"]) == 2


def test_main_db_row_errors_returns_two(monkeypatch):
    monkeypatch.setattr(mod, "fetch_kline_tencent", lambda code, days: RECORD)
    monkeypatch.setattr(mod, "insert_kline", lambda *a, **k: (0, 0, 1))
    assert mod.main(["--stocks", "000001.SZ"]) == 2
