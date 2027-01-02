"""4-5：数据源金丝雀探针回归测试（不联网、不连库）。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from datetime import date, datetime
from pathlib import Path

from shared.trading_calendar import CN_TZ

MODULE = Path(__file__).resolve().parents[2] / "scripts" / "canary_data_sources.py"
spec = importlib.util.spec_from_file_location("canary_data_sources", MODULE)
canary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(canary)


def _quote_body(sh_price: str = "1338.97", sz_price: str = "10.50") -> str:
    def row(sym: str, name: str, code: str, price: str) -> str:
        fields = ["0"] * 45
        fields[0] = "1"
        fields[1] = name
        fields[2] = code
        fields[3] = price
        fields[30] = "20261218200000"
        return f'v_{sym}="{"~".join(fields)}";\n'

    return row("sh600519", "贵州茅台", "600519", sh_price) + row(
        "sz000001", "平安银行", "000001", sz_price
    )


def test_tencent_probe_ok_with_two_rows():
    result = canary.probe_tencent_quote(fetch=lambda url, timeout: _quote_body())
    assert result["status"] == "ok"
    assert result["prices"] == {"sh600519": 1338.97, "sz000001": 10.5}


def test_tencent_probe_fails_on_missing_row_short_fields_and_zero_price():
    missing = canary.probe_tencent_quote(
        fetch=lambda url, timeout: 'v_sh600519="' + ("~".join(["0"] * 45)) + '";\n'
    )
    assert missing["status"] == "fail"
    assert "missing sz000001" in missing["detail"]

    short = canary.probe_tencent_quote(
        fetch=lambda url, timeout: 'v_sh600519="1~A~600519~10";\nv_sz000001="1~B~000001~5";\n'
    )
    assert short["status"] == "fail"
    assert "fields=" in short["detail"]

    zero = canary.probe_tencent_quote(fetch=lambda url, timeout: _quote_body(sh_price="0"))
    assert zero["status"] == "fail"
    assert "price='0'" in zero["detail"]


def test_tencent_probe_fails_on_fetch_exception():
    def boom(url: str, timeout: float) -> str:
        raise TimeoutError("timed out")

    result = canary.probe_tencent_quote(fetch=boom)
    assert result["status"] == "fail"
    assert "TimeoutError" in result["detail"]


def test_expected_latest_trade_date_rules():
    # 交易日 10:00 → 尚未收盘入库，期望上一交易日
    assert canary.expected_latest_trade_date(datetime(2026, 12, 18, 10, 0, tzinfo=CN_TZ)) == date(
        2026, 12, 17
    )
    # 交易日 19:00 → 期望当日
    assert canary.expected_latest_trade_date(datetime(2026, 12, 18, 19, 0, tzinfo=CN_TZ)) == date(
        2026, 12, 18
    )
    # 周六 → 期望周五
    assert canary.expected_latest_trade_date(datetime(2026, 12, 19, 10, 0, tzinfo=CN_TZ)) == date(
        2026, 12, 18
    )
    # 国庆休市日 → 期望节前最后交易日 9/30
    assert canary.expected_latest_trade_date(datetime(2026, 10, 1, 10, 0, tzinfo=CN_TZ)) == date(
        2026, 9, 30
    )


def test_db_probe_ok_and_fail_variants(monkeypatch):
    now = datetime(2026, 12, 18, 19, 0, tzinfo=CN_TZ)
    ok = canary.probe_db_daily_quote(
        now=now,
        database_url="postgresql://u:p@localhost/db",
        query_fn=lambda url, expected, timeout: (date(2026, 12, 18), 4800),
    )
    assert ok["status"] == "ok"
    assert ok["expected_date"] == "2026-12-18"
    assert ok["rows_on_expected"] == 4800

    stale = canary.probe_db_daily_quote(
        now=now,
        database_url="postgresql://u:p@localhost/db",
        query_fn=lambda url, expected, timeout: (date(2026, 12, 17), 4800),
    )
    assert stale["status"] == "fail"
    assert "stale" in stale["detail"]

    empty = canary.probe_db_daily_quote(
        now=now,
        database_url="postgresql://u:p@localhost/db",
        query_fn=lambda url, expected, timeout: (date(2026, 12, 18), 0),
    )
    assert empty["status"] == "fail"

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CANARY_DATABASE_URL", raising=False)
    missing_url = canary.probe_db_daily_quote(now=now)
    assert missing_url["status"] == "fail"
    assert "DATABASE_URL" in missing_url["detail"]


def test_db_probe_sanitizes_credentials_in_errors():
    def boom(url: str, expected: date, timeout: float) -> tuple[date | None, int]:
        raise RuntimeError("could not connect to postgresql://user:secretpass@127.0.0.1:15432/db")

    result = canary.probe_db_daily_quote(
        now=datetime(2026, 12, 18, 19, 0, tzinfo=CN_TZ),
        database_url="postgresql://user:secretpass@127.0.0.1:15432/db",
        query_fn=boom,
    )
    assert result["status"] == "fail"
    assert "secretpass" not in result["detail"]
    assert "://***@" in result["detail"]


def test_run_probe_subprocess_handles_ok_exit_timeout_and_bad_output():
    def make_runner(returncode=0, stdout="", stderr="", exc=None):
        def runner(cmd, capture_output, text, timeout):
            assert "--probe" in cmd and "tencent_quote" in cmd
            if exc is not None:
                raise exc
            return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

        return runner

    ok = canary.run_probe_subprocess(
        "tencent_quote",
        20,
        runner=make_runner(stdout=json.dumps({"probe": "tencent_quote", "status": "ok"})),
    )
    assert ok["status"] == "ok"

    bad_exit = canary.run_probe_subprocess(
        "tencent_quote",
        20,
        runner=make_runner(returncode=1, stdout="", stderr="boom"),
    )
    assert bad_exit["status"] == "fail"
    assert "exit=1" in bad_exit["detail"]

    timed_out = canary.run_probe_subprocess(
        "tencent_quote",
        20,
        runner=make_runner(exc=subprocess.TimeoutExpired(cmd=["x"], timeout=20)),
    )
    assert timed_out["status"] == "fail"
    assert "timeout" in timed_out["detail"]

    invalid = canary.run_probe_subprocess(
        "tencent_quote", 20, runner=make_runner(stdout="not json")
    )
    assert invalid["status"] == "fail"
    assert "invalid child output" in invalid["detail"]

    child_fail = canary.run_probe_subprocess(
        "tencent_quote",
        20,
        runner=make_runner(stdout=json.dumps({"probe": "tencent_quote", "status": "fail"})),
    )
    assert child_fail["status"] == "fail"
    assert "child reported failure" in child_fail["detail"]

    seen: dict[str, list[str]] = {}

    def capture_cmd(cmd, capture_output, text, timeout):
        seen["cmd"] = list(cmd)
        return subprocess.CompletedProcess(
            cmd, 0, json.dumps({"probe": "db_daily_quote", "status": "ok"}), ""
        )

    canary.run_probe_subprocess(
        "db_daily_quote", 20, database_url="postgresql://u:p@localhost/db", runner=capture_cmd
    )
    assert "--database-url" in seen["cmd"]
    assert seen["cmd"][seen["cmd"].index("--database-url") + 1] == "postgresql://u:p@localhost/db"


def test_main_fails_loudly_and_skips_alert_when_requested(monkeypatch, capsys):
    fail_result = {"probe": "tencent_quote", "status": "fail", "detail": "source down"}
    monkeypatch.setattr(canary, "run_probe_subprocess", lambda name, timeout, **kw: fail_result)
    rc = canary.main(["--probes", "tencent_quote", "--timeout", "1", "--json", "--no-alert"])
    captured = capsys.readouterr()
    assert rc == 1
    report = json.loads(captured.out.strip())
    assert report["status"] == "fail"
    assert "数据源金丝雀" in captured.err


def test_main_child_mode_and_alert_formatting(monkeypatch, capsys):
    monkeypatch.setattr(
        canary,
        "probe_tencent_quote",
        lambda timeout=10.0: {"probe": "tencent_quote", "status": "ok"},
    )
    assert canary.main(["--probe", "tencent_quote", "--timeout", "5"]) == 0
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ok"

    alert = canary.format_alert(
        [
            {"probe": "tencent_quote", "status": "ok"},
            {"probe": "db_daily_quote", "status": "fail", "detail": "stale"},
        ]
    )
    assert "探针失败" in alert and "db_daily_quote: stale" in alert
    assert "tencent_quote:" not in alert


def test_send_feishu_alert_returns_bool_on_http_outcome():
    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    assert canary.send_feishu_alert(
        "hi", "http://example.invalid/hook", urlopen=lambda req, timeout: _Resp()
    )
    assert not canary.send_feishu_alert(
        "hi",
        "http://example.invalid/hook",
        urlopen=lambda req, timeout: (_ for _ in ()).throw(OSError("x")),
    )


def test_tencent_kline_probe_ok_and_fail_cases():
    ok_body = json.dumps(
        {
            "code": 0,
            "data": {
                "sh600519": {
                    "qfqday": [["2026-12-31", "1500", "1568.000", "1570", "1490", "20000"]]
                }
            },
        }
    )
    ok = canary.probe_tencent_kline(fetch=lambda url, timeout: ok_body)
    assert ok["status"] == "ok"
    assert ok["latest_date"] == "2026-12-31"
    assert ok["close"] == 1568.0

    assert (
        canary.probe_tencent_kline(fetch=lambda u, t: json.dumps({"code": 1, "msg": "e"}))["status"]
        == "fail"
    )
    assert (
        canary.probe_tencent_kline(
            fetch=lambda u, t: json.dumps({"code": 0, "data": {"sh600519": {}}})
        )["status"]
        == "fail"
    )
    assert (
        canary.probe_tencent_kline(
            fetch=lambda u, t: json.dumps({"code": 0, "data": {"sh600519": {"qfqday": [["bad"]]}}})
        )["status"]
        == "fail"
    )
    assert canary.probe_tencent_kline(fetch=lambda u, t: "not json")["status"] == "fail"


def test_sina_kline_probe_ok_and_fail_cases():
    ok_body = json.dumps([{"day": "2026-12-31", "open": "1500", "close": "1568.0"}])
    ok = canary.probe_sina_kline(fetch=lambda url, timeout: ok_body)
    assert ok["status"] == "ok"
    assert ok["close"] == 1568.0

    assert canary.probe_sina_kline(fetch=lambda u, t: "[]")["status"] == "fail"
    assert (
        canary.probe_sina_kline(
            fetch=lambda u, t: json.dumps([{"day": "2026-12-31", "close": "0"}])
        )["status"]
        == "fail"
    )
    assert (
        canary.probe_sina_kline(fetch=lambda u, t: json.dumps({"not": "list"}))["status"] == "fail"
    )


def test_yahoo_us_probe_ok_and_fail_cases():
    ok_body = json.dumps(
        {
            "chart": {
                "error": None,
                "result": [
                    {
                        "meta": {"symbol": "AAPL"},
                        "timestamp": [1, 2],
                        "indicators": {"quote": [{"close": [330.1, 337.3]}]},
                    }
                ],
            }
        }
    )
    ok = canary.probe_yahoo_us(fetch=lambda url, timeout: ok_body)
    assert ok["status"] == "ok"
    assert ok["latest_close"] == 337.3

    bad_symbol = json.dumps({"chart": {"result": [{"meta": {"symbol": "TSLA"}}]}})
    assert canary.probe_yahoo_us(fetch=lambda u, t: bad_symbol)["status"] == "fail"
    assert (
        canary.probe_yahoo_us(
            fetch=lambda u, t: json.dumps(
                {"chart": {"error": {"code": "Not Found"}, "result": None}}
            )
        )["status"]
        == "fail"
    )
    assert (
        canary.probe_yahoo_us(fetch=lambda u, t: json.dumps({"chart": {"result": []}}))["status"]
        == "fail"
    )


def test_registry_covers_all_probes_and_unknown_is_fail(monkeypatch):
    assert set(canary.DEFAULT_PROBES) <= set(canary.ALL_PROBES)
    assert set(canary.PROBE_FUNCS) | {"db_daily_quote"} == set(canary.ALL_PROBES)
    unknown = canary._run_single("no_such_probe", 5)
    assert unknown["status"] == "fail"
    assert "unknown probe" in unknown["detail"]
    monkeypatch.setattr(
        canary,
        "probe_tencent_kline",
        lambda timeout=10.0: {"probe": "tencent_kline", "status": "ok"},
    )
    assert canary.main(["--probe", "tencent_kline", "--timeout", "3", "--no-alert"]) == 0
