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

探针：
  - `tencent_quote`：抓 `qt.gtimg.cn` 的 sh600519+sz000001，严格校验两行都存在、
    字段数 >= 40、现价 > 0；
  - `db_daily_quote`：查询 `daily_quote` 最新交易日与「当前应已入库的最近交易日」
    （交易日内 18:00 前期望上一交易日，18:00 后/非交易日期望最近交易日，按
    `shared.trading_calendar` 排除周末与 2026 休市表），缺失即失败。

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

DEFAULT_PROBES = ("tencent_quote", "db_daily_quote")
TENCENT_URL = "https://qt.gtimg.cn/q=sh600519,sz000001"
TENCENT_SYMBOLS = ("sh600519", "sz000001")
DB_READY_TIME = time(18, 0)
TENCENT_MIN_FIELDS = 40
_CRED_RE = re.compile(r"://[^@\s/]+@")


def _sanitize(text: object) -> str:
    return _CRED_RE.sub("://***@", str(text))


def _fetch_text(url: str, timeout: float) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("gbk", errors="ignore")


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


def _run_single(name: str, timeout: float, database_url: str | None = None) -> dict[str, Any]:
    if name == "tencent_quote":
        return probe_tencent_quote(timeout=timeout)
    if name == "db_daily_quote":
        return probe_db_daily_quote(timeout=timeout, database_url=database_url)
    return {"probe": name, "status": "fail", "detail": f"unknown probe: {name!r}"}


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
    parser.add_argument("--probe", choices=["tencent_quote", "db_daily_quote"])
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
