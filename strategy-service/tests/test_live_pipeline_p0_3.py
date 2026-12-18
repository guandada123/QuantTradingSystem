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


def test_portfolio_valid_empty_fallback_retains_primary_failure(tmp_path):
    write_case(tmp_path, None, {"positions": {}}, "portfolio.json")
    status = live.read_claw_snapshot(read_watchlist=False)["sources"]["portfolio"]
    assert (status["source"], status["status"], status["reason"]) == (
        "fallback",
        "empty",
        "missing",
    )
    assert status["empty"] is True and status["errors"] == {"primary": "missing"}


def test_watchlist_valid_empty_fallback_retains_primary_failure(tmp_path):
    write_case(tmp_path, {}, [], "watchlist.json")
    status = live.read_claw_snapshot()["sources"]["watchlist"]
    assert (status["source"], status["status"], status["reason"]) == (
        "fallback",
        "empty",
        "invalid_schema",
    )
    assert status["empty"] is True and status["errors"] == {"primary": "invalid_schema"}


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


def test_path_replacement_after_open_keeps_original_bytes_and_mtime(tmp_path, monkeypatch):
    write_case(tmp_path, {"positions": {}, "cash": 1}, None, "portfolio.json")
    path = tmp_path / "primary" / "portfolio.json"
    replacement = tmp_path / "fresh.json"
    replacement.write_text('{"positions": {}, "cash": 2}')
    old = time.time() - live.CLAW_SOURCE_MAX_AGE_SECONDS - 3600
    os.utime(path, (old, old))
    real_open = Path.open

    def open_then_replace(self, *args, **kwargs):
        stream = real_open(self, *args, **kwargs)
        if self == path:
            replacement.replace(path)
        return stream

    monkeypatch.setattr(Path, "open", open_then_replace)
    value, status = live._read_claw_source("portfolio.json", live._valid_portfolio, {})
    assert value["cash"] == 1
    assert status["freshness"] == "stale"


def test_exact_byte_limit_and_one_byte_over(tmp_path, monkeypatch):
    path = tmp_path / "source.json"
    monkeypatch.setattr(live, "CLAW_SOURCE_MAX_BYTES", 16)
    path.write_bytes(b"{}".ljust(16))
    assert live._try_load(path)[:2] == ({}, None)
    path.write_bytes(b"{}".ljust(17))
    assert live._try_load(path) == (None, "too_large", None)


def test_reader_never_requests_more_than_limit_plus_one(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    stream = MagicMock()
    stream.__enter__.return_value = stream
    stream.read.return_value = b" " * (live.CLAW_SOURCE_MAX_BYTES + 1)
    monkeypatch.setattr(Path, "open", lambda self, mode: stream)
    assert live._try_load(tmp_path / "large") == (None, "too_large", None)
    stream.read.assert_called_once_with(live.CLAW_SOURCE_MAX_BYTES + 1)


def test_future_mtime_and_exact_freshness_threshold(monkeypatch):
    from unittest.mock import Mock

    now = 1_800_000_000
    clock = Mock()
    clock.now.return_value.timestamp.return_value = now
    monkeypatch.setattr(live, "datetime", clock)
    threshold = live.CLAW_SOURCE_MAX_AGE_SECONDS
    assert live._source_freshness(now + 0.25) == ("unknown", None)
    assert live._source_freshness(now - threshold) == ("fresh", threshold)
    assert live._source_freshness(now - threshold - 0.25) == ("stale", threshold)


def test_oversized_file_is_rejected_before_parsing(tmp_path):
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


def test_normalize_ts_code_supports_bj_and_existing_suffix():
    assert live.normalize_ts_code("000001") == "000001.SZ"
    assert live.normalize_ts_code("300750") == "300750.SZ"
    assert live.normalize_ts_code("600519") == "600519.SH"
    assert live.normalize_ts_code("830799") == "830799.BJ"
    assert live.normalize_ts_code("430047") == "430047.BJ"
    assert live.normalize_ts_code("920002") == "920002.BJ"
    assert live.normalize_ts_code("600519.SH") == "600519.SH"
    assert live.normalize_ts_code(" 000001 ") == "000001.SZ"


def test_build_stock_list_normalizes_bj_and_suffixed_codes():
    snapshot = {
        "portfolio": {
            "positions": {
                "830799": {"name": "北交A"},
                "600519.SH": {"name": "茅台"},
            }
        },
        "watchlist": [{"code": "430047", "name": "北交B"}],
    }
    stocks = live.build_stock_list(snapshot)
    assert [s["ts_code"] for s in stocks] == ["830799.BJ", "600519.SH", "430047.BJ"]
    assert [s["source"] for s in stocks] == ["portfolio", "portfolio", "watchlist"]


def test_fetch_realtime_quotes_uses_bj_prefix(monkeypatch):
    captured: list[str] = []

    class _EmptyResp:
        def read(self):
            return b""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=15):
        captured.append(req.full_url)
        return _EmptyResp()

    monkeypatch.setattr(live.urllib.request, "urlopen", fake_urlopen)
    live.fetch_realtime_quotes([{"ts_code": "920002.BJ"}])
    assert len(captured) == 1
    assert "bj920002" in captured[0]


def _tencent_quote_line(
    symbol: str, name: str, code: str, price: str = "1338.97", quote_time: str = "20261218131000"
) -> str:
    """构造腾讯行情原始行：v_<symbol>="1~name~code~price~..."（payload 第 0 段是类型标志 1）。"""
    fields = ["0"] * 45
    fields[0] = "1"
    fields[1] = name
    fields[2] = code
    fields[3] = price
    fields[4] = "1330.00"
    fields[5] = "1335.00"
    fields[6] = "1000"
    fields[9] = "1338.00"
    fields[10] = "1339.00"
    fields[30] = quote_time
    fields[32] = "0.67"
    fields[33] = "1340.00"
    fields[34] = "1320.00"
    fields[37] = "1000000"
    return "v_" + symbol + '="' + "~".join(fields) + '";\n'


class _QuoteResp:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_fetch_realtime_quotes_maps_by_line_prefix_not_fields0(monkeypatch):
    body = _tencent_quote_line("sh600519", "贵州茅台", "600519").encode("gbk")
    monkeypatch.setattr(live.urllib.request, "urlopen", lambda req, timeout=15: _QuoteResp(body))
    quotes = live.fetch_realtime_quotes([{"ts_code": "600519.SH"}])
    assert set(quotes) == {"600519.SH"}
    assert quotes["600519.SH"]["current_price"] == 1338.97
    assert quotes["600519.SH"]["name"] == "贵州茅台"
    assert quotes["600519.SH"]["source_timestamp"] == "2026-12-18T13:10:00"


def test_fetch_realtime_quotes_missing_source_time_is_none(monkeypatch):
    body = _tencent_quote_line("sh600519", "贵州茅台", "600519", quote_time="").encode("gbk")
    monkeypatch.setattr(live.urllib.request, "urlopen", lambda req, timeout=15: _QuoteResp(body))
    quotes = live.fetch_realtime_quotes([{"ts_code": "600519.SH"}])
    assert quotes["600519.SH"]["source_timestamp"] is None


def test_parse_quote_source_time_handles_invalid_values():
    assert live._parse_quote_source_time("20261218131000") == "2026-12-18T13:10:00"
    assert live._parse_quote_source_time("20261218131000extra") == "2026-12-18T13:10:00"
    assert live._parse_quote_source_time("") is None
    assert live._parse_quote_source_time("0") is None
    assert live._parse_quote_source_time(None) is None
    assert live._parse_quote_source_time("20261332000000") is None
    assert live._parse_quote_source_time("2026121813100x") is None


def test_fetch_realtime_quotes_ignores_unrequested_symbol_and_empty_key(monkeypatch):
    body = (
        _tencent_quote_line("sh600519", "贵州茅台", "600519")
        + _tencent_quote_line("sz000001", "平安银行", "000001", price="10.50")
    ).encode("gbk")
    monkeypatch.setattr(live.urllib.request, "urlopen", lambda req, timeout=15: _QuoteResp(body))
    quotes = live.fetch_realtime_quotes([{"ts_code": "600519.SH"}])
    assert set(quotes) == {"600519.SH"}
    assert "" not in quotes
