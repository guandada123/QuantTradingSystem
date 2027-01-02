#!/usr/bin/env python3
"""数据源金丝雀探针（4-5，2026-12-19）。

设计要点（与计划一致）：
  - **独立进程 + 硬超时 fail loudly**：父进程为每个探针启动独立子进程
    （`--probe <name>`），用 subprocess.run(timeout=...) 施加硬超时；子进程
    崩溃 / 超时 / 非零退出 / 输出不可解析 一律判失败，父进程退出码非零。
  - **不绑定被监控服务**：Tencent 行情直接 HTTP；daily_quote 直连 Postgres，
    不调用 strategy-service 的 HTTP 接口。
  - **告警**：失败时若环境有 FEISHU_WEBHOOK，发送一条文本告警（告警失败不改
    退出码——仍然 exit 1）；测试或离线场景用 `--no-alert` 关闭。

探针（2027-01-02 起扩为注册表式：新增探针只需写一个 `probe_*` 函数并登记进
`PROBE_FUNCS` + `ALL_PROBES`）：
  - `tencent_quote`：抓 `qt.gtimg.cn` 的 sh600519+sz000001，严格校验两行都存在、
    字段数 >= 40、现价 > 0；
  - `db_daily_quote`：查询 `daily_quote` 最新交易日与「当前应已入库的最近交易日」
    （交易日内 18:00 前期望上一交易日，18:00 后/非交易日期望最近交易日，按
    `shared.trading_calendar` 排除周末与休市表），缺失即失败；
  - `tencent_kline`：抓 `web.ifzq.gtimg.cn` 前复权日K（sh600519 近 5 根），校验
    `code==0`、`data.sh600519.qfqday` 非空、末行日期/收盘价合法且 > 0；
  - `sina_kline`：抓 `money.finance.sina.com.cn` 日K，校验 JSON 数组非空、末行
    day 合法且 close > 0；
  - `yahoo_us`：抓 `query1.finance.yahoo.com` 的 AAPL 5 日线，校验 chart.result
    非空、symbol==AAPL、有 timestamp 且最后收盘价 > 0（美股监控/价格校验源）。

用法：
  python3 scripts/canary_data_sources.py --timeout 20
  python3 scripts/canary_data_sources.py --probes tencent_quote --timeout 15 --json
  python3 scripts/canary_data_sources.py --probe tencent_quote --timeout 10  # 子进程入口
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.trading_calendar import is_trading_day, to_beijing, trading_days_between  # noqa: E402

ALL_PROBES = (
    "tencent_quote",
    "db_daily_quote",
    "tencent_kline",
    "sina_kline",
    "yahoo_us",
)
DEFAULT_PROBES = ALL_PROBES
TENCENT_URL = "https://qt.gtimg.cn/q=sh600519,sz000001"
TENCENT_SYMBOLS = ("sh600519", "sz000001")
TENCENT_KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh600519,day,,,5,qfq"
SINA_KLINE_URL = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "CN_MarketData.getKLineData?symbol=sh600519&scale=240&ma=no&datalen=5"
)
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=5d&interval=1d"
DB_READY_TIME = time(18, 0)
TENCENT_MIN_FIELDS = 40
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CRED_RE = re.compile(r"://[^@\s/]+@")


def _sanitize(text: object) -> str:
    return _CRED_RE.sub("://***@", str(text))


def _fetch_text(url: str, timeout: float) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("gbk", errors="ignore")


def _fetch_text_utf8(url: str, timeout: float) -> str:
    """UTF-8 抓取（K 线 / 美股等 JSON 接口，响应仅含 ASCII 与转义，GBK 解码也不出错但用 UTF-8 更正确）。"""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", errors="ignore")


def _fail(probe: str, detail: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"probe": probe, "status": "fail", "detail": detail}
    out.update(extra)
    return out


def probe_tencent_kline(
    fetch: Callable[[str, float], str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """腾讯前复权日 K 探针（web.ifzq.gtimg.cn）：结构完整 + 末行日期/收盘价合法。"""
    fetcher = fetch or _fetch_text_utf8
    try:
        body = fetcher(TENCENT_KLINE_URL, timeout)
    except Exception as exc:  # noqa: BLE001
        return _fail("tencent_kline", f"fetch failed: {type(exc).__name__}: {_sanitize(exc)}")
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return _fail("tencent_kline", f"invalid json: {body[:120]!r:.120}")
    if not isinstance(payload, dict) or payload.get("code") != 0:
        code = payload.get("code") if isinstance(payload, dict) else None
        msg = payload.get("msg") if isinstance(payload, dict) else ""
        return _fail("tencent_kline", f"code={code!r} msg={msg!r:.80}")
    node = (payload.get("data") or {}).get("sh600519") or {}
    rows = node.get("qfqday") or node.get("day") or []
    if not isinstance(rows, list) or len(rows) < 1:
        return _fail("tencent_kline", "empty kline rows (data.sh600519.qfqday)")
    last = rows[-1]
    if not isinstance(last, list) or len(last) < 6:
        return _fail("tencent_kline", f"last row malformed: {str(last)[:120]}")
    day_s, close_s = str(last[0]), str(last[2])  # [date, open, close, high, low, volume]
    try:
        close = float(close_s)
    except ValueError:
        close = 0.0
    if not _DATE_RE.match(day_s) or close <= 0:
        return _fail("tencent_kline", f"last row invalid date={day_s!r} close={close_s!r}")
    return {
        "probe": "tencent_kline",
        "status": "ok",
        "detail": "ok",
        "rows": len(rows),
        "latest_date": day_s,
        "close": close,
    }


def probe_sina_kline(
    fetch: Callable[[str, float], str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """新浪日 K 探针（money.finance.sina.com.cn）：JSON 数组非空 + 末行 day/close 合法。"""
    fetcher = fetch or _fetch_text_utf8
    try:
        body = fetcher(SINA_KLINE_URL, timeout)
    except Exception as exc:  # noqa: BLE001
        return _fail("sina_kline", f"fetch failed: {type(exc).__name__}: {_sanitize(exc)}")
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return _fail("sina_kline", f"invalid json: {body[:120]!r:.120}")
    if not isinstance(payload, list) or not payload:
        return _fail("sina_kline", f"empty/invalid payload: {str(payload)[:120]}")
    last = payload[-1]
    if not isinstance(last, dict):
        return _fail("sina_kline", f"last row malformed: {str(last)[:120]}")
    day_s = str(last.get("day") or "")
    close_s = str(last.get("close") or "")
    try:
        close = float(close_s)
    except ValueError:
        close = 0.0
    if not _DATE_RE.match(day_s) or close <= 0:
        return _fail("sina_kline", f"last row invalid day={day_s!r} close={close_s!r}")
    return {
        "probe": "sina_kline",
        "status": "ok",
        "detail": "ok",
        "rows": len(payload),
        "latest_date": day_s,
        "close": close,
    }


def probe_yahoo_us(
    fetch: Callable[[str, float], str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """雅虎美股探针（query1.finance.yahoo.com）：chart.result 非空、symbol==AAPL、有收盘价。"""
    fetcher = fetch or _fetch_text_utf8
    try:
        body = fetcher(YAHOO_CHART_URL, timeout)
    except Exception as exc:  # noqa: BLE001
        return _fail("yahoo_us", f"fetch failed: {type(exc).__name__}: {_sanitize(exc)}")
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return _fail("yahoo_us", f"invalid json: {body[:120]!r:.120}")
    chart = payload.get("chart") if isinstance(payload, dict) else None
    if not isinstance(chart, dict):
        return _fail("yahoo_us", f"missing chart: {str(payload)[:120]}")
    if chart.get("error"):
        return _fail("yahoo_us", f"chart.error={str(chart.get('error'))[:120]}")
    results = chart.get("result") or []
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return _fail("yahoo_us", "chart.result empty")
    result = results[0]
    meta = result.get("meta") or {}
    symbol = str(meta.get("symbol") or "")
    if symbol != "AAPL":
        return _fail("yahoo_us", f"unexpected symbol={symbol!r} (expected 'AAPL')")
    timestamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0] or {}
    closes = [c for c in (quote.get("close") or []) if c is not None]
    if not timestamps or not closes:
        return _fail("yahoo_us", f"empty series timestamps={len(timestamps)} closes={len(closes)}")
    try:
        latest = float(closes[-1])
    except (TypeError, ValueError):
        latest = 0.0
    if latest <= 0:
        return _fail("yahoo_us", f"latest close invalid: {closes[-1]!r}")
    return {
        "probe": "yahoo_us",
        "status": "ok",
        "detail": "ok",
        "symbol": symbol,
        "latest_close": latest,
    }


def probe_tencent_quote(
    fetch: Callable[[str, float], str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """腾讯实时行情探针：两行齐全、字段完整、现价 > 0。"""
    fetcher = fetch or _fetch_text
    try:
        body = fetcher(TENCENT_URL, timeout)
    except Exception as exc:  # noqa: BLE001
        return {
            "probe": "tencent_quote",
            "status": "fail",
            "detail": f"fetch failed: {type(exc).__name__}: {_sanitize(exc)}",
        }
    errors: list[str] = []
    prices: dict[str, float] = {}
    for sym in TENCENT_SYMBOLS:
        marker = f'v_{sym}="'
        if marker not in body:
            errors.append(f"missing {sym} row")
            continue
        payload = body.split(marker, 1)[1].split('"', 1)[0]
        fields = payload.split("~")
        if len(fields) < TENCENT_MIN_FIELDS:
            errors.append(f"{sym} fields={len(fields)} < {TENCENT_MIN_FIELDS}")
            continue
        try:
            price = float(fields[3])
        except (ValueError, IndexError):
            price = 0.0
        if price <= 0:
            errors.append(f"{sym} price={fields[3]!r} <= 0")
        else:
            prices[sym] = price
    if errors:
        return {"probe": "tencent_quote", "status": "fail", "detail": "; ".join(errors)}
    return {"probe": "tencent_quote", "status": "ok", "detail": "ok", "prices": prices}


def expected_latest_trade_date(now: datetime | None = None) -> date:
    """应已入库的最近交易日：交易日内 18:00 前取上一交易日，否则取当日/最近交易日。"""
    bj = to_beijing(now)
    today = bj.date()
    cutoff = today
    if is_trading_day(today) and bj.time() < DB_READY_TIME:
        cutoff = today - timedelta(days=1)
    days = trading_days_between(cutoff - timedelta(days=20), cutoff)
    return days[-1] if days else cutoff


def _default_db_query(database_url: str, expected: date, timeout: float) -> tuple[date | None, int]:
    import psycopg2

    dsn = database_url.replace("postgresql+psycopg2://", "postgresql://", 1)
    conn = psycopg2.connect(dsn, connect_timeout=max(1, int(timeout)))
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT max(trade_date), count(*) FILTER (WHERE trade_date = %s) FROM daily_quote",
                (expected,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None, 0
    return row[0], int(row[1] or 0)


def probe_db_daily_quote(
    *,
    now: datetime | None = None,
    database_url: str | None = None,
    query_fn: Callable[[str, date, float], tuple[date | None, int]] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """daily_quote 新鲜度探针：期望交易日必须至少有一行。"""
    expected = expected_latest_trade_date(now)
    url = database_url or os.environ.get("CANARY_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if query_fn is None:
        if not url:
            return {
                "probe": "db_daily_quote",
                "status": "fail",
                "detail": "missing DATABASE_URL / CANARY_DATABASE_URL",
                "expected_date": expected.isoformat(),
            }
        query = _default_db_query
    else:
        query = query_fn
    try:
        latest, rows = query(url or "", expected, timeout)
    except Exception as exc:  # noqa: BLE001
        return {
            "probe": "db_daily_quote",
            "status": "fail",
            "detail": f"db query failed: {type(exc).__name__}: {_sanitize(exc)}",
            "expected_date": expected.isoformat(),
        }
    latest_iso = latest.isoformat() if latest else None
    if latest is None or latest < expected or rows < 1:
        return {
            "probe": "db_daily_quote",
            "status": "fail",
            "detail": (
                f"daily_quote stale: latest={latest_iso} expected>={expected.isoformat()} "
                f"rows_on_expected={rows}"
            ),
            "expected_date": expected.isoformat(),
            "latest_date": latest_iso,
            "rows_on_expected": rows,
        }
    return {
        "probe": "db_daily_quote",
        "status": "ok",
        "detail": "ok",
        "expected_date": expected.isoformat(),
        "latest_date": latest_iso,
        "rows_on_expected": rows,
    }


# 探针注册表：探针名 → 模块内函数名（存名字而非函数对象，便于测试 monkeypatch 模块属性；
# 仅依赖 timeout 的 HTTP 探针；db_daily_quote 需要 database_url，单独分支）
PROBE_FUNCS: dict[str, str] = {
    "tencent_quote": "probe_tencent_quote",
    "tencent_kline": "probe_tencent_kline",
    "sina_kline": "probe_sina_kline",
    "yahoo_us": "probe_yahoo_us",
}


def _run_single(name: str, timeout: float, database_url: str | None = None) -> dict[str, Any]:
    if name == "db_daily_quote":
        return probe_db_daily_quote(timeout=timeout, database_url=database_url)
    func_name = PROBE_FUNCS.get(name)
    if func_name is None:
        return {"probe": name, "status": "fail", "detail": f"unknown probe: {name!r}"}
    fn = globals().get(func_name)
    if not callable(fn):
        return _fail(name, f"probe function missing: {func_name}")
    return fn(timeout=timeout)


def run_probe_subprocess(
    name: str,
    timeout: float,
    *,
    python: str | None = None,
    script: Path | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    database_url: str | None = None,
) -> dict[str, Any]:
    """以独立子进程运行单个探针，父进程施加硬超时；任何异常都转为 fail 结果。"""
    inner_timeout = max(1.0, timeout * 0.8)
    cmd = [
        python or sys.executable,
        str(script or Path(__file__).resolve()),
        "--probe",
        name,
        "--timeout",
        f"{inner_timeout:g}",
    ]
    if database_url:
        cmd.extend(["--database-url", database_url])
    try:
        proc = runner(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {
            "probe": name,
            "status": "fail",
            "detail": f"timeout after {timeout:g}s (subprocess killed)",
        }
    except OSError as exc:
        return {"probe": name, "status": "fail", "detail": f"spawn failed: {_sanitize(exc)}"}
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        tail = " | ".join(
            part for part in (stdout.splitlines()[-1] if stdout else "", stderr[-200:]) if part
        )
        return {
            "probe": name,
            "status": "fail",
            "detail": f"exit={proc.returncode}; {tail}",
        }
    try:
        data = json.loads(stdout.splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return {
            "probe": name,
            "status": "fail",
            "detail": f"invalid child output: {stdout[:200]!r}",
        }
    if not isinstance(data, dict) or data.get("status") != "ok":
        return {
            "probe": name,
            "status": "fail",
            "detail": f"child reported failure: {json.dumps(data, ensure_ascii=False, default=str)[:300]}",
        }
    return data


def format_alert(results: list[dict[str, Any]]) -> str:
    failed = [r for r in results if r.get("status") != "ok"]
    lines = ["🚨 [QTS 数据源金丝雀] 探针失败"]
    for item in failed:
        lines.append(f"- {item.get('probe', '?')}: {str(item.get('detail', '?'))[:200]}")
    lines.append("请检查外部行情源或 daily_quote 入库链路。")
    return "\n".join(lines)


def send_feishu_alert(
    text: str,
    webhook: str,
    timeout: float = 5.0,
    urlopen: Callable[..., Any] = urllib.request.urlopen,
) -> bool:
    body = json.dumps({"msg_type": "text", "content": {"text": text}}, ensure_ascii=False).encode(
        "utf-8"
    )
    request = urllib.request.Request(
        webhook, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urlopen(request, timeout=timeout) as resp:  # noqa: S310
            status = getattr(resp, "status", 200)
            return 200 <= int(status) < 300
    except Exception:  # noqa: BLE001
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QTS 数据源金丝雀（独立进程 + 硬超时）")
    parser.add_argument("--probe", choices=list(ALL_PROBES))
    parser.add_argument("--probes", default=",".join(DEFAULT_PROBES))
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-alert", action="store_true")
    args = parser.parse_args(argv)

    if args.probe:
        result = _run_single(args.probe, args.timeout, database_url=args.database_url)
        print(json.dumps(result, ensure_ascii=False, default=str))
        return 0 if result.get("status") == "ok" else 1

    names = [name.strip() for name in args.probes.split(",") if name.strip()]
    results = [
        run_probe_subprocess(name, args.timeout, database_url=args.database_url) for name in names
    ]
    failed = [r for r in results if r.get("status") != "ok"]
    report = {
        "status": "ok" if not failed else "fail",
        "timeout_seconds": args.timeout,
        "probes": results,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, default=str))
    else:
        for item in results:
            mark = "✅" if item.get("status") == "ok" else "❌"
            print(f"{mark} {item.get('probe')}: {item.get('detail') or 'ok'}")
    if failed:
        alert = format_alert(results)
        print(alert, file=sys.stderr)
        webhook = os.environ.get("FEISHU_WEBHOOK")
        if webhook and not args.no_alert:
            sent = send_feishu_alert(alert, webhook)
            print(f"alert_sent={sent}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
