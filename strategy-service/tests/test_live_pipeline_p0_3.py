import importlib.util
import json
import os
import time
from pathlib import Path

MODULE = Path(__file__).parents[1] / "scripts" / "live_pipeline.py"
spec = importlib.util.spec_from_file_location("live_pipeline_p0_3", MODULE)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


def write_case(tmp_path, primary, fallback, filename):
    live.CLAW_SIM_DIR = tmp_path / "primary"
    live._FALLBACK_SIM_DIR = tmp_path / "fallback"
    for directory, value in ((live.CLAW_SIM_DIR, primary), (live._FALLBACK_SIM_DIR, fallback)):
        directory.mkdir(parents=True, exist_ok=True)
        if value is not None:
            (directory / filename).write_text(json.dumps(value))


def test_portfolio_valid_empty_is_distinct(tmp_path):
    write_case(tmp_path, {"positions": {}, "cash": 10, "config": {}}, None, "portfolio.json")
    value, status = live._read_claw_source("portfolio.json", live._valid_portfolio, {})
    assert value["positions"] == {}
    assert status["status"] == "empty"
    assert status["source"] == "primary"


def test_primary_bad_fallback_valid_reports_reason(tmp_path):
    write_case(
        tmp_path,
        {"positions": []},
        {"positions": {"600000": {"name": "合成"}}, "cash": 8},
        "portfolio.json",
    )
    value, status = live._read_claw_source("portfolio.json", live._valid_portfolio, {})
    assert "600000" in value["positions"]
    assert status["status"] == "fallback"
    assert status["source"] == "fallback"
    assert "invalid_schema" in status["reason"]


def test_invalid_both_does_not_raise_and_build_list_is_empty(tmp_path):
    write_case(tmp_path, {"positions": []}, ["wrong"], "portfolio.json")
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    assert snapshot["sources"]["portfolio"]["status"] == "unavailable"
    assert live.build_stock_list(snapshot) == []


def test_watchlist_bad_fallback_and_report_transparency(tmp_path):
    write_case(
        tmp_path, [{"code": 123}], [{"code": "000001", "name": "合成观察"}], "watchlist.json"
    )
    snapshot = live.read_claw_snapshot()
    stocks = live.build_stock_list(snapshot)
    report = live.generate_report(stocks, {}, snapshot)
    assert stocks[0]["source"] == "watchlist"
    assert report["summary"]["total_stocks"] == 1
    assert report["claw_sources"]["watchlist"]["status"] == "fallback"
    assert "watchlist_only" in report


def test_manual_stocks_mark_watchlist_not_read(tmp_path):
    write_case(tmp_path, {"positions": {}, "cash": 1}, [{"code": "000001"}], "watchlist.json")
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    report = live.generate_report(
        [{"ts_code": "000001.SZ", "name": "手动", "source": "manual"}], {}, snapshot
    )
    assert report["claw_sources"]["watchlist"]["status"] == "not_read"
    assert report["claw_sources"]["watchlist"]["reason"] == "manual_stocks"


def test_healthy_primary_and_cash_flow_into_report(tmp_path):
    write_case(
        tmp_path,
        {"positions": {"600000": {"name": "合成", "volume": 100}}, "cash": 123.4, "config": {}},
        None,
        "portfolio.json",
    )
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    assert snapshot["sources"]["portfolio"]["status"] == "healthy"
    report = live.generate_report([], {}, snapshot)
    assert report["summary"]["portfolio_value"] == 123.4
    assert report["claw_sources"]["portfolio"]["reason"] == "primary_valid"


# ── M3: 读取健壮性（编码 / 大小 / freshness） ──


def test_decode_error_is_not_labelled_invalid_json(tmp_path):
    write_case(tmp_path, {"positions": {}, "cash": 0}, None, "portfolio.json")
    # 覆盖为非法 UTF-8 字节，确保 UnicodeDecodeError 被单独归类
    (tmp_path / "primary" / "portfolio.json").write_bytes(b'{"positions": \xff\xfe}')
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    status = snapshot["sources"]["portfolio"]
    assert status["status"] == "unavailable"
    assert "decode_error" in status["reason"]
    assert "invalid_json" not in status["reason"]


def test_oversized_file_is_rejected_before_reading(tmp_path):
    live.CLAW_SIM_DIR = tmp_path / "primary"
    live._FALLBACK_SIM_DIR = tmp_path / "fallback"
    (tmp_path / "primary").mkdir(parents=True, exist_ok=True)
    (tmp_path / "fallback").mkdir(parents=True, exist_ok=True)
    # 超过上限的合法前缀 JSON：内容本身能解析，但必须先因体积被拒绝
    padding = "x" * (live.CLAW_SOURCE_MAX_BYTES + 1)
    (tmp_path / "primary" / "portfolio.json").write_text(
        '{"positions": {}, "cash": 0, "pad": "' + padding + '"}'
    )
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    status = snapshot["sources"]["portfolio"]
    assert status["status"] == "unavailable"
    assert "too_large" in status["reason"]


def test_freshness_is_fresh_for_newly_written_file(tmp_path):
    write_case(tmp_path, {"positions": {}, "cash": 1}, None, "portfolio.json")
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    status = snapshot["sources"]["portfolio"]
    assert status["freshness"] == "fresh"
    assert isinstance(status["age_seconds"], int)
    assert status["age_seconds"] >= 0


def test_freshness_is_stale_past_threshold_and_status_unaffected(tmp_path):
    write_case(tmp_path, {"positions": {}, "cash": 1}, None, "portfolio.json")
    stale_epoch = time.time() - live.CLAW_SOURCE_MAX_AGE_SECONDS - 3600
    os.utime(tmp_path / "primary" / "portfolio.json", (stale_epoch, stale_epoch))
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    status = snapshot["sources"]["portfolio"]
    # 陈旧只体现在 freshness，不改变读取有效性判定
    assert status["status"] == "empty"
    assert status["freshness"] == "stale"
    assert status["age_seconds"] > live.CLAW_SOURCE_MAX_AGE_SECONDS


def test_stale_primary_keeps_healthy_status_but_flags_freshness(tmp_path):
    write_case(
        tmp_path,
        {"positions": {"600000": {"name": "合成", "volume": 100}}, "cash": 5, "config": {}},
        None,
        "portfolio.json",
    )
    stale_epoch = time.time() - live.CLAW_SOURCE_MAX_AGE_SECONDS - 7200
    os.utime(tmp_path / "primary" / "portfolio.json", (stale_epoch, stale_epoch))
    snapshot = live.read_claw_snapshot(read_watchlist=False)
    status = snapshot["sources"]["portfolio"]
    assert status["status"] == "healthy"
    assert status["freshness"] == "stale"
