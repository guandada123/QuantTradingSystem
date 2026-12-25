#!/usr/bin/env python3
"""历史回测批量重算：旧口径 vs 新口径（5-6，2026-12-19）。

目的
----
在**同一份行情数据**上，用两个版本的引擎（旧 git revision 的隔离副本 + 当前
`ENGINE_SEMANTICS_VERSION=2.1` 引擎）跑同一批 (标的 × 策略) 组合，量化成交时点
（A2/F1）、期末约束（A3/F2）与 2026-12 指标修复对回测结果的影响，并产出 2.1
语义下的新基线记录。

约束
----
- 只读：不写数据库、不修改旧 `backtest_results` / `backtest_reports` /
  `walk_forward_results` 行（旧结果保档，见 `docs/backtest-artifact-policy.md`）。
  行情仅用只读 SELECT（`--from-db`）或离线 JSON（`--bars-json`）。
- 旧引擎代码通过 `git archive <rev> strategy-service` 提取到临时目录，在隔离子
  进程中运行（同一解释器、同一份 bars 输入），不 checkout、不改工作树。
- 对比使用策略**默认参数**（`strategy_params={策略: {}}`，不注入个股参数），
  因此差异只来自引擎/指标口径，不来自个股参数或数据源。
- 报告中的数值只描述「修复前 vs 修复后」的机械差异，不构成盈利承诺。

用法
----
  # 同数据双引擎对比（旧 rev 可多次给出；不传则只产出当前 2.1 新基线）
  python3 scripts/recompute_backtest_baseline.py --from-db \\
      --legacy-rev fe1aff5 --legacy-rev 0000db7 \\
      --output report.json --markdown-output report.md

  # 离线 JSON：{ts_code: [{"trade_date": "20230103", "open": ..., ...}]}
  python3 scripts/recompute_backtest_baseline.py --bars-json bars.json \\
      --ts-codes 000001.SZ --strategies ma-cross --legacy-rev 0000db7
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCRIPT_PATH = Path(__file__).resolve()
_SERVICE_DIR = _SCRIPT_PATH.parent.parent  # strategy-service/
_REPO_ROOT = _SERVICE_DIR.parent
_LEGACY_WORKER_FLAG = "--legacy-worker"

DEFAULT_TS_CODES = ("000001.SZ", "600519.SH", "300750.SZ", "002049.SZ")
DEFAULT_STRATEGIES = (
    "ma-cross",
    "breakout",
    "rsi",
    "macd",
    "kdj",
    "vwm",
    "bollinger",
    "adx",
    "obv",
    "vbm",
    "vpb",
    "combo-vwm-bbr",
)
DEFAULT_START_DATE = "20230101"
DEFAULT_END_DATE = "20251231"
DEFAULT_INITIAL_CASH = 1_000_000.0
LEGACY_TIMEOUT_SECONDS = 600

_METRIC_KEYS = (
    "total_return",
    "annual_return",
    "sharpe_ratio",
    "max_drawdown",
    "win_rate",
    "profit_factor",
    "avg_hold_days",
)

_LIMITATIONS = [
    "数据来自本地 quant_trading.daily_quote（只读 SELECT；未做额外复权处理）；"
    "2026-12-21 已回补 2025 年数据（1,105,681 行 / 4,613 只），故窗口可选 2023-01-01..2025-12-31。",
    "旧引擎由 git archive <rev> 提取到临时目录隔离运行，与当前引擎共用同一份 bars、"
    "同一组策略默认参数（strategy_params={策略:{}}，不注入个股参数）；"
    "因此差异只来自引擎/指标口径，不来自数据源或个股参数。",
    "vwm/bollinger/combo-vwm-bbr 的个股参数（stock_*_params.json）未参与本对比；"
    "其重优化评估见 scripts/evaluate_stock_params_reopt.py。",
    "只读重算：未写 DB、未覆盖 backtest_results(54行)/backtest_reports(97行)/"
    "walk_forward_results(0行) 旧产物；旧产物仍按 A5 版本字段标失效。",
    "初始资金默认 1,000,000（A 股 1 手=100 股；600519.SH 1 手约 17 万，10 万本金无法成交）；"
    "收益率按比例计算，资金规模只影响能否买满 1 手。",
    "结果为样本内机械重算对比，不构成盈利承诺，不得单独作为策略收益结论外推。",
]


def _round(value: Any, digits: int = 6) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _cell_key(ts_code: str, strategy: str) -> str:
    return f"{ts_code}|{strategy}"


def _to_iso_date(date_str: str) -> str:
    s = str(date_str).replace("-", "").strip()
    if len(s) != 8 or not s.isdigit():
        raise ValueError(f"非法日期: {date_str}")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def _normalize_bar(bar: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(bar, dict):
        return None
    trade_date = str(bar.get("trade_date") or bar.get("date") or "").replace("-", "").strip()
    if len(trade_date) != 8 or not trade_date.isdigit():
        return None
    raw_vol = bar.get("vol")
    if raw_vol is None:
        raw_vol = bar.get("volume", 0)
    try:
        return {
            "trade_date": trade_date,
            "open": float(bar.get("open", 0) or 0),
            "high": float(bar.get("high", 0) or 0),
            "low": float(bar.get("low", 0) or 0),
            "close": float(bar.get("close", 0) or 0),
            "vol": int(float(raw_vol or 0)),
            "amount": float(bar.get("amount", 0) or 0),
        }
    except (TypeError, ValueError):
        return None


def normalize_bars(bars: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """规范化 bars：去重（按 trade_date，后者覆盖前者）并按日期升序。"""
    by_date: dict[str, dict[str, Any]] = {}
    for raw in bars or []:
        item = _normalize_bar(raw)
        if item is not None:
            by_date[item["trade_date"]] = item
    return [by_date[d] for d in sorted(by_date)]


def slice_bars(
    bars: list[dict[str, Any]] | None, start_date: str, end_date: str
) -> list[dict[str, Any]]:
    start = str(start_date).replace("-", "")
    end = str(end_date).replace("-", "")
    return [b for b in normalize_bars(bars) if start <= b["trade_date"] <= end]


def load_bars_from_json(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    """从离线 JSON 加载行情；支持 {ts_code: [bars]} 或带 ts_code 字段的行列表。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    result: dict[str, list[dict[str, Any]]] = {}
    if isinstance(data, dict):
        for code, rows in data.items():
            if isinstance(rows, list):
                result[str(code)] = normalize_bars(rows)
    elif isinstance(data, list):
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in data:
            if isinstance(row, dict) and row.get("ts_code"):
                grouped.setdefault(str(row["ts_code"]), []).append(row)
        for code, rows in grouped.items():
            result[code] = normalize_bars(rows)
    return result


def load_bars_from_db(
    ts_codes: list[str] | tuple[str, ...], start_date: str, end_date: str
) -> dict[str, list[dict[str, Any]]]:
    """只读查询 daily_quote（纯 SELECT）；失败时按空处理由调用方报告。"""
    if str(_SERVICE_DIR) not in sys.path:
        sys.path.insert(0, str(_SERVICE_DIR))
    if str(_REPO_ROOT) not in sys.path:
        sys.path.append(str(_REPO_ROOT))
    from models.database import get_db_session
    from sqlalchemy import bindparam, text

    stmt = text(
        "SELECT ts_code, trade_date, open, high, low, close, volume, amount "
        "FROM daily_quote "
        "WHERE ts_code IN :codes AND trade_date >= :start AND trade_date <= :end "
        "ORDER BY ts_code, trade_date"
    ).bindparams(bindparam("codes", expanding=True))
    params = {
        "codes": list(ts_codes),
        "start": _to_iso_date(start_date),
        "end": _to_iso_date(end_date),
    }
    result: dict[str, list[dict[str, Any]]] = {}
    with get_db_session() as db:
        rows = db.execute(stmt, params).fetchall()
    for row in rows:
        code = str(row[0])
        bar = _normalize_bar(
            {
                "trade_date": row[1],
                "open": row[2],
                "high": row[3],
                "low": row[4],
                "close": row[5],
                "volume": row[6],
                "amount": row[7],
            }
        )
        if bar is not None:
            result.setdefault(code, []).append(bar)
    return result


def metrics_from_result(result: Any) -> dict[str, Any]:
    """从 BacktestResult（旧/新两版字段兼容）提取对比用指标。"""
    metrics: dict[str, Any] = {}
    for key in _METRIC_KEYS:
        metrics[key] = _round(getattr(result, key, None))
    metrics["total_trades"] = int(getattr(result, "total_trades", 0) or 0)
    metrics["winning_trades"] = int(getattr(result, "winning_trades", 0) or 0)
    metrics["losing_trades"] = int(getattr(result, "losing_trades", 0) or 0)
    trades = list(getattr(result, "trades", []) or [])
    dates = [str(getattr(t, "date", "")) for t in trades]
    metrics["trade_dates"] = dates
    metrics["first_trade_date"] = dates[0] if dates else None
    metrics["last_trade_date"] = dates[-1] if dates else None
    ledger = getattr(result, "ledger_reconciliation", None)
    metrics["ledger_ok"] = ledger.get("ok") if isinstance(ledger, dict) else None
    return metrics


def attach_jesse_score(metrics: dict[str, Any]) -> dict[str, Any]:
    """附加 5-5 jesse_score（缺失/非法指标返回 None，不抛错）。"""
    enriched = dict(metrics)
    try:
        if str(_SERVICE_DIR) not in sys.path:
            sys.path.insert(0, str(_SERVICE_DIR))
        from services.holdout_eval import jesse_score

        enriched["jesse_score"] = jesse_score(metrics)
    except Exception:
        enriched["jesse_score"] = None
    return enriched


def run_current_cell(
    bars: list[dict[str, Any]],
    ts_code: str,
    strategy: str,
    start_date: str,
    end_date: str,
    initial_cash: float,
) -> dict[str, Any]:
    """用当前（2.1）引擎跑单个 (标的, 策略) 组合；默认参数。"""
    if str(_SERVICE_DIR) not in sys.path:
        sys.path.insert(0, str(_SERVICE_DIR))
    if str(_REPO_ROOT) not in sys.path:
        sys.path.append(str(_REPO_ROOT))
    from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine

    cfg = BacktestConfig(
        ts_codes=[ts_code],
        strategies=[strategy],
        start_date=start_date,
        end_date=end_date,
        initial_cash=float(initial_cash),
    )
    engine = EnhancedBacktestEngine(cfg)
    result = engine.run(
        data={ts_code: bars},
        benchmark_data=[],
        strategy_params={strategy: {}},
    )
    return attach_jesse_score(metrics_from_result(result))


def _extract_revision(rev: str, dest_dir: Path) -> str:
    """用 git archive 提取旧 revision 的 strategy-service 到临时目录（不改工作树）。"""
    proc = subprocess.run(
        ["git", "-C", str(_REPO_ROOT), "archive", rev, "strategy-service"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git archive {rev} 失败: {proc.stderr.decode(errors='replace')[:300]}")
    sha_proc = subprocess.run(
        ["git", "-C", str(_REPO_ROOT), "rev-parse", rev],
        capture_output=True,
        text=True,
        check=True,
    )
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        base = dest_dir.resolve()
        for member in tar.getmembers():
            if not member.isfile():
                continue
            target = (dest_dir / member.name).resolve()
            # 防路径穿越（git archive 只会产 strategy-service/ 下常规文件）
            if not str(target).startswith(str(base) + os.sep):
                raise RuntimeError(f"git archive 含非法路径: {member.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is not None:
                target.write_bytes(extracted.read())
    return sha_proc.stdout.strip()


def _legacy_worker_main(argv: list[str]) -> int:
    """隔离进程入口：在旧版代码目录里执行回测并写结果 JSON。"""
    parser = argparse.ArgumentParser(description="legacy backtest worker（内部使用）")
    parser.add_argument("--legacy-dir", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    legacy_dir = str(Path(args.legacy_dir).resolve())
    if legacy_dir not in sys.path:
        sys.path.insert(0, legacy_dir)
    if str(_REPO_ROOT) not in sys.path:
        sys.path.append(str(_REPO_ROOT))
    os.chdir(legacy_dir)

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    try:
        from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine
    except Exception as exc:  # 旧代码无法导入时，把错误写回给主进程
        for job in payload.get("jobs", []):
            out[job["key"]] = {"error": f"import_error: {type(exc).__name__}: {exc}"}
        Path(args.output).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return 0

    defaults = payload.get("defaults", {})
    for job in payload.get("jobs", []):
        key = job["key"]
        try:
            cfg = BacktestConfig(
                ts_codes=[job["ts_code"]],
                strategies=[job["strategy"]],
                start_date=defaults.get("start_date", DEFAULT_START_DATE),
                end_date=defaults.get("end_date", DEFAULT_END_DATE),
                initial_cash=float(defaults.get("initial_cash", DEFAULT_INITIAL_CASH)),
            )
            engine = EnhancedBacktestEngine(cfg)
            result = engine.run(
                data={job["ts_code"]: job["bars"]},
                benchmark_data=[],
                strategy_params={job["strategy"]: {}},
            )
            out[key] = metrics_from_result(result)
        except Exception as exc:
            out[key] = {"error": f"{type(exc).__name__}: {exc}"}
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return 0


def run_legacy_revision(
    rev: str,
    bars_by_code: dict[str, list[dict[str, Any]]],
    ts_codes: list[str] | tuple[str, ...],
    strategies: list[str] | tuple[str, ...],
    start_date: str,
    end_date: str,
    initial_cash: float,
    timeout: int = LEGACY_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """提取旧 revision 并在隔离子进程里跑完所有 cell。"""
    tmp_base = Path(tempfile.mkdtemp(prefix="qts-legacy-"))
    try:
        try:
            sha = _extract_revision(rev, tmp_base)
        except Exception as exc:
            return {"rev": rev, "sha": None, "error": str(exc), "results": {}}
        legacy_service_dir = tmp_base / "strategy-service"
        jobs = []
        for code in ts_codes:
            bars = bars_by_code.get(code) or []
            if not bars:
                continue
            for strategy in strategies:
                jobs.append(
                    {
                        "key": _cell_key(code, strategy),
                        "ts_code": code,
                        "strategy": strategy,
                        "bars": bars,
                    }
                )
        in_path = tmp_base / "jobs.json"
        out_path = tmp_base / "results.json"
        in_path.write_text(
            json.dumps(
                {
                    "defaults": {
                        "start_date": start_date,
                        "end_date": end_date,
                        "initial_cash": float(initial_cash),
                    },
                    "jobs": jobs,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(_SCRIPT_PATH),
                    _LEGACY_WORKER_FLAG,
                    "--legacy-dir",
                    str(legacy_service_dir),
                    "--input",
                    str(in_path),
                    "--output",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                cwd=str(legacy_service_dir),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"rev": rev, "sha": sha, "error": f"timeout>{timeout}s", "results": {}}
        if proc.returncode != 0 or not out_path.exists():
            detail = (proc.stderr or proc.stdout or "")[-500:]
            return {
                "rev": rev,
                "sha": sha,
                "error": f"worker_exit={proc.returncode}: {detail}",
                "results": {},
            }
        results = json.loads(out_path.read_text(encoding="utf-8"))
        return {"rev": rev, "sha": sha, "error": None, "results": results}
    finally:
        shutil.rmtree(tmp_base, ignore_errors=True)


def _delta(new_value: Any, old_value: Any) -> float | None:
    if new_value is None or old_value is None:
        return None
    try:
        return round(float(new_value) - float(old_value), 6)
    except (TypeError, ValueError):
        return None


def _dates_shifted_later(legacy_dates: list[str], current_dates: list[str]) -> bool:
    """同笔数下，当前每笔成交日期是否都晚于旧日期（A2 成交时点后移）。"""
    if not legacy_dates or len(legacy_dates) != len(current_dates):
        return False
    return all(c > o for c, o in zip(current_dates, legacy_dates, strict=True))


def classify_cell_change(
    legacy: dict[str, Any] | None, current: dict[str, Any] | None
) -> list[str]:
    """规则化解释：只陈述可观测差异，不臆测收益归因。"""
    if not current or "error" in current:
        return ["当前引擎结果缺失/出错，无法对比"]
    if not legacy or "error" in legacy:
        return ["旧引擎结果缺失/出错，无法对比"]
    notes: list[str] = []
    legacy_trades = int(legacy.get("total_trades", 0) or 0)
    current_trades = int(current.get("total_trades", 0) or 0)
    legacy_dates = [str(d) for d in legacy.get("trade_dates") or []]
    current_dates = [str(d) for d in current.get("trade_dates") or []]
    if legacy_trades == 0 and current_trades == 0:
        notes.append("两版本均无成交（策略在该窗口未触发信号）；差异仅来自空仓净值口径")
        return notes
    if legacy_trades == current_trades and _dates_shifted_later(legacy_dates, current_dates):
        notes.append("成交日期整体后移（A2/F1：signal[t] → 下一可交易 bar 开盘价成交）；笔数不变")
    elif legacy_trades != current_trades:
        notes.append(
            f"成交笔数 {legacy_trades} → {current_trades}：信号集合/可执行性变化"
            "（指标修复或 A2 涨跌停/停牌/末日约束）"
        )
    elif legacy_dates == current_dates:
        notes.append("成交日期一致：差异来自成交价/成本/期末净值口径")
    else:
        notes.append("成交日期有变化（非整体后移）")
    tr_delta = _delta(current.get("total_return"), legacy.get("total_return"))
    if tr_delta is not None:
        notes.append(f"总收益差 {tr_delta:+.4f}")
    return notes


def _summarize_current(items: list[dict[str, Any]]) -> dict[str, Any]:
    by_strategy: dict[str, dict[str, Any]] = {}
    for item in items:
        if not item["data_available"] or not item["current"]:
            continue
        if "error" in item["current"]:
            continue
        s = item["strategy"]
        bucket = by_strategy.setdefault(
            s,
            {
                "n_cells": 0,
                "n_positive_return": 0,
                "n_with_trades": 0,
                "returns": [],
                "sharpes": [],
                "drawdowns": [],
                "trades": 0,
            },
        )
        cur = item["current"]
        bucket["n_cells"] += 1
        ret = cur.get("total_return")
        if ret is not None:
            bucket["returns"].append(float(ret))
            if ret > 0:
                bucket["n_positive_return"] += 1
        if cur.get("sharpe_ratio") is not None:
            bucket["sharpes"].append(float(cur["sharpe_ratio"]))
        if cur.get("max_drawdown") is not None:
            bucket["drawdowns"].append(float(cur["max_drawdown"]))
        bucket["n_with_trades"] += 1 if int(cur.get("total_trades", 0) or 0) > 0 else 0
        bucket["trades"] += int(cur.get("total_trades", 0) or 0)

    out: dict[str, Any] = {}
    for s, bucket in by_strategy.items():
        n = bucket["n_cells"]
        returns = bucket["returns"]
        out[s] = {
            "n_cells": n,
            "n_positive_return": bucket["n_positive_return"],
            "n_with_trades": bucket["n_with_trades"],
            "mean_total_return": _round(sum(returns) / len(returns)) if returns else None,
            "mean_sharpe_ratio": (
                _round(sum(bucket["sharpes"]) / len(bucket["sharpes"]))
                if bucket["sharpes"]
                else None
            ),
            "mean_max_drawdown": (
                _round(sum(bucket["drawdowns"]) / len(bucket["drawdowns"]))
                if bucket["drawdowns"]
                else None
            ),
            "total_trades": bucket["trades"],
        }
    all_returns = [
        float(it["current"]["total_return"])
        for it in items
        if it["data_available"]
        and it["current"]
        and "error" not in it["current"]
        and it["current"].get("total_return") is not None
    ]
    return {
        "by_strategy": out,
        "n_cells_with_current": len(all_returns),
        "mean_total_return_all": (
            _round(sum(all_returns) / len(all_returns)) if all_returns else None
        ),
        "n_positive_return_cells": sum(1 for r in all_returns if r > 0),
    }


def _summarize_comparison(items: list[dict[str, Any]], rev: str) -> dict[str, Any]:
    by_strategy: dict[str, dict[str, Any]] = {}
    n_compared = 0
    n_changed = 0
    n_trade_changed = 0
    abs_deltas: list[float] = []
    for item in items:
        legacy_entry = (item["legacy"] or {}).get(rev) or {}
        legacy = legacy_entry.get("metrics")
        current = item["current"]
        if not item["data_available"] or not legacy or "error" in legacy:
            continue
        if not current or "error" in current:
            continue
        n_compared += 1
        tr_delta = _delta(current.get("total_return"), legacy.get("total_return"))
        trade_delta = int(current.get("total_trades", 0) or 0) - int(
            legacy.get("total_trades", 0) or 0
        )
        s = item["strategy"]
        bucket = by_strategy.setdefault(
            s,
            {"n_compared": 0, "n_changed": 0, "trade_delta_total": 0, "deltas": []},
        )
        bucket["n_compared"] += 1
        if trade_delta != 0:
            n_trade_changed += 1
        if tr_delta is not None:
            bucket["deltas"].append(tr_delta)
            abs_deltas.append(abs(tr_delta))
            if abs(tr_delta) > 1e-9:
                n_changed += 1
                bucket["n_changed"] += 1
        bucket["trade_delta_total"] += trade_delta
    out: dict[str, Any] = {}
    for s, bucket in by_strategy.items():
        deltas = bucket["deltas"]
        out[s] = {
            "n_compared": bucket["n_compared"],
            "n_changed": bucket["n_changed"],
            "trade_delta_total": bucket["trade_delta_total"],
            "mean_total_return_delta": (_round(sum(deltas) / len(deltas)) if deltas else None),
        }
    return {
        "n_cells_compared": n_compared,
        "n_changed_total_return": n_changed,
        "n_trade_count_changed": n_trade_changed,
        "mean_abs_total_return_delta": (
            _round(sum(abs_deltas) / len(abs_deltas)) if abs_deltas else None
        ),
        "by_strategy": out,
    }


def build_report(
    *,
    bars_by_code: dict[str, list[dict[str, Any]]],
    ts_codes: list[str] | tuple[str, ...],
    strategies: list[str] | tuple[str, ...],
    start_date: str,
    end_date: str,
    initial_cash: float,
    current_results: dict[str, dict[str, Any]],
    legacy_runs: list[dict[str, Any]],
    data_source: str,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """组装对比报告（纯函数，不读不写外部状态）。"""
    ts_codes = list(ts_codes)
    strategies = list(strategies)
    items: list[dict[str, Any]] = []
    for code in ts_codes:
        bars = bars_by_code.get(code) or []
        data_meta = {
            "bars": len(bars),
            "first": bars[0]["trade_date"] if bars else None,
            "last": bars[-1]["trade_date"] if bars else None,
        }
        for strategy in strategies:
            key = _cell_key(code, strategy)
            available = bool(bars)
            current = current_results.get(key)
            legacy_map: dict[str, Any] = {}
            deltas_map: dict[str, Any] = {}
            explanation_map: dict[str, list[str]] = {}
            for run in legacy_runs:
                rev = run["rev"]
                legacy = (run.get("results") or {}).get(key)
                legacy_map[rev] = {
                    "sha": run.get("sha"),
                    "metrics": legacy,
                    "error": run.get("error"),
                }
                if not available or not legacy or "error" in legacy:
                    deltas_map[rev] = None
                    explanation_map[rev] = ["缺少可比结果（无数据或引擎出错）"]
                    continue
                if not current or "error" in current:
                    deltas_map[rev] = None
                    explanation_map[rev] = ["当前引擎结果缺失，无法对比"]
                    continue
                deltas_map[rev] = {
                    "total_return": _delta(current.get("total_return"), legacy.get("total_return")),
                    "sharpe_ratio": _delta(current.get("sharpe_ratio"), legacy.get("sharpe_ratio")),
                    "max_drawdown": _delta(current.get("max_drawdown"), legacy.get("max_drawdown")),
                    "win_rate": _delta(current.get("win_rate"), legacy.get("win_rate")),
                    "total_trades": int(current.get("total_trades", 0) or 0)
                    - int(legacy.get("total_trades", 0) or 0),
                    "first_trade_date": {
                        "legacy": legacy.get("first_trade_date"),
                        "current": current.get("first_trade_date"),
                    },
                }
                explanation_map[rev] = classify_cell_change(legacy, current)
            items.append(
                {
                    "ts_code": code,
                    "strategy": strategy,
                    "data_available": available,
                    "data": data_meta,
                    "legacy": legacy_map,
                    "current": current,
                    "deltas": deltas_map,
                    "explanation": explanation_map,
                }
            )

    report: dict[str, Any] = {
        "report_id": "qts-backtest-recompute-2.1",
        "generated_at": generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engine_semantics_version": "2.1",
        "window": {
            "start_date": str(start_date).replace("-", ""),
            "end_date": str(end_date).replace("-", ""),
            "initial_cash": float(initial_cash),
            "slippage": 0.001,
            "commission_rate": 0.00025,
            "stamp_tax": 0.001,
        },
        "data_source": data_source,
        "ts_codes": ts_codes,
        "strategies": strategies,
        "legacy_revs": [
            {"rev": run["rev"], "sha": run.get("sha"), "error": run.get("error")}
            for run in legacy_runs
        ],
        "data_coverage": {
            code: {
                "bars": len(bars_by_code.get(code) or []),
                "first": (bars_by_code.get(code) or [{}])[0].get("trade_date")
                if bars_by_code.get(code)
                else None,
                "last": (bars_by_code.get(code) or [{}])[-1].get("trade_date")
                if bars_by_code.get(code)
                else None,
            }
            for code in ts_codes
        },
        "summary": {
            "n_cells": len(items),
            "n_cells_with_data": sum(1 for it in items if it["data_available"]),
            "n_cells_without_data": sum(1 for it in items if not it["data_available"]),
            "n_cells_with_trades_current": sum(
                1
                for it in items
                if it["data_available"]
                and it["current"]
                and "error" not in it["current"]
                and int(it["current"].get("total_trades", 0) or 0) > 0
            ),
            "current_baseline": _summarize_current(items),
            "comparisons": {
                run["rev"]: _summarize_comparison(items, run["rev"]) for run in legacy_runs
            },
        },
        "items": items,
        "limitations": list(_LIMITATIONS),
    }
    return report


def format_markdown(report: dict[str, Any]) -> str:
    """生成可读 markdown 摘要（表格 + 汇总）。"""
    window = report.get("window", {})
    lines: list[str] = []
    lines.append(f"# 回测重算对比（2.1） {window.get('start_date')}..{window.get('end_date')}")
    lines.append("")
    revs = [r["rev"] for r in report.get("legacy_revs", [])]
    lines.append(f"- 生成时间：{report.get('generated_at')}")
    lines.append(f"- 数据源：{report.get('data_source')}")
    lines.append(f"- 旧版本：{', '.join(revs) if revs else '（无，仅新基线）'}")
    lines.append("")
    header = ["标的", "策略", "新收益", "新trades", "新jesse"]
    for rev in revs:
        header.extend([f"旧收益({rev})", f"Δ收益({rev})", f"Δtrades({rev})"])
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] * len(header)) + "|")
    for item in report.get("items", []):
        cur = item.get("current") or {}
        if not item.get("data_available"):
            row = [item["ts_code"], item["strategy"], "无数据", "", ""]
            for _ in revs:
                row.extend(["", "", ""])
            lines.append("| " + " | ".join(row) + " |")
            continue
        if "error" in cur:
            row = [item["ts_code"], item["strategy"], f"error:{cur['error']}", "", ""]
            for _ in revs:
                row.extend(["", "", ""])
            lines.append("| " + " | ".join(row) + " |")
            continue
        row = [
            item["ts_code"],
            item["strategy"],
            f"{cur.get('total_return')}",
            f"{cur.get('total_trades')}",
            f"{cur.get('jesse_score')}",
        ]
        for rev in revs:
            legacy = ((item.get("legacy") or {}).get(rev) or {}).get("metrics") or {}
            delta = (item.get("deltas") or {}).get(rev) or {}
            if not legacy or "error" in legacy:
                row.extend(["", "", ""])
                continue
            row.extend(
                [
                    f"{legacy.get('total_return')}",
                    f"{delta.get('total_return')}",
                    f"{delta.get('total_trades')}",
                ]
            )
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## 汇总（按策略，新基线）")
    lines.append("")
    lines.append(
        "| 策略 | 格数 | 正收益格 | 有成交格 | 平均收益 | 平均Sharpe | 平均回撤 | 总trades |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")
    by_strategy = report.get("summary", {}).get("current_baseline", {}).get("by_strategy", {})
    for s, agg in by_strategy.items():
        lines.append(
            f"| {s} | {agg.get('n_cells')} | {agg.get('n_positive_return')} | "
            f"{agg.get('n_with_trades')} | {agg.get('mean_total_return')} | "
            f"{agg.get('mean_sharpe_ratio')} | {agg.get('mean_max_drawdown')} | "
            f"{agg.get('total_trades')} |"
        )
    comparisons = report.get("summary", {}).get("comparisons", {})
    for rev, comp in comparisons.items():
        lines.append("")
        lines.append(f"## 对比汇总（旧 rev={rev} → 当前 2.1）")
        lines.append("")
        lines.append(
            f"- 可比格数 {comp.get('n_cells_compared')}；收益变化格数 "
            f"{comp.get('n_changed_total_return')}；成交笔数变化格数 "
            f"{comp.get('n_trade_count_changed')}；平均绝对收益差 "
            f"{comp.get('mean_abs_total_return_delta')}"
        )
        lines.append("")
        lines.append("| 策略 | 可比格 | 变化格 | 平均收益差 | trades差合计 |")
        lines.append("|---|---|---|---|---|")
        for s, agg in comp.get("by_strategy", {}).items():
            lines.append(
                f"| {s} | {agg.get('n_compared')} | {agg.get('n_changed')} | "
                f"{agg.get('mean_total_return_delta')} | {agg.get('trade_delta_total')} |"
            )
    lines.append("")
    lines.append("## 限制")
    lines.append("")
    for lim in report.get("limitations", []):
        lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == _LEGACY_WORKER_FLAG:
        return _legacy_worker_main(args_list[1:])

    parser = argparse.ArgumentParser(
        description="历史回测批量重算：旧版本 vs 当前 2.1 口径（只读）"
    )
    parser.add_argument("--bars-json", default="", help="离线行情 JSON {ts_code: [bars]}")
    parser.add_argument("--from-db", action="store_true", help="只读查询 daily_quote")
    parser.add_argument("--ts-codes", default=",".join(DEFAULT_TS_CODES))
    parser.add_argument("--strategies", default=",".join(DEFAULT_STRATEGIES))
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", default=DEFAULT_END_DATE)
    parser.add_argument("--initial-cash", type=float, default=DEFAULT_INITIAL_CASH)
    parser.add_argument(
        "--legacy-rev",
        action="append",
        default=[],
        help="旧版本 git revision（可重复给出）；缺省仅产出当前 2.1 基线",
    )
    parser.add_argument("--output", default="", help="JSON 报告输出路径")
    parser.add_argument("--markdown-output", default="", help="markdown 摘要输出路径")
    args = parser.parse_args(args_list)

    if not args.bars_json and not args.from_db:
        parser.error("需要 --bars-json 或 --from-db 之一")

    ts_codes = _split_csv(args.ts_codes)
    strategies = _split_csv(args.strategies)
    start_date = str(args.start_date).replace("-", "")
    end_date = str(args.end_date).replace("-", "")

    if args.bars_json:
        raw_bars = load_bars_from_json(args.bars_json)
        data_source = f"bars-json:{args.bars_json}"
    else:
        raw_bars = load_bars_from_db(ts_codes, start_date, end_date)
        data_source = "postgres:quant_trading.daily_quote(read_only)"

    bars_by_code: dict[str, list[dict[str, Any]]] = {}
    for code in ts_codes:
        bars_by_code[code] = slice_bars(raw_bars.get(code) or [], start_date, end_date)

    current_results: dict[str, dict[str, Any]] = {}
    for code in ts_codes:
        bars = bars_by_code.get(code) or []
        for strategy in strategies:
            key = _cell_key(code, strategy)
            if not bars:
                current_results[key] = {"error": "no_data"}
                continue
            try:
                current_results[key] = run_current_cell(
                    bars, code, strategy, start_date, end_date, args.initial_cash
                )
            except Exception as exc:
                current_results[key] = {"error": f"{type(exc).__name__}: {exc}"}

    legacy_runs: list[dict[str, Any]] = []
    for rev in args.legacy_rev:
        legacy_runs.append(
            run_legacy_revision(
                rev,
                bars_by_code,
                ts_codes,
                strategies,
                start_date,
                end_date,
                args.initial_cash,
            )
        )

    report = build_report(
        bars_by_code=bars_by_code,
        ts_codes=ts_codes,
        strategies=strategies,
        start_date=start_date,
        end_date=end_date,
        initial_cash=args.initial_cash,
        current_results=current_results,
        legacy_runs=legacy_runs,
        data_source=data_source,
    )
    markdown = format_markdown(report)

    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if args.markdown_output:
        Path(args.markdown_output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.markdown_output).write_text(markdown, encoding="utf-8")

    summary = report["summary"]
    print(
        json.dumps(
            {
                "n_cells": summary["n_cells"],
                "n_cells_with_data": summary["n_cells_with_data"],
                "n_cells_with_trades_current": summary["n_cells_with_trades_current"],
                "legacy_revs": report["legacy_revs"],
                "current_mean_total_return": summary["current_baseline"].get(
                    "mean_total_return_all"
                ),
                "comparisons": {
                    rev: {
                        "n_cells_compared": comp["n_cells_compared"],
                        "n_changed_total_return": comp["n_changed_total_return"],
                        "n_trade_count_changed": comp["n_trade_count_changed"],
                    }
                    for rev, comp in summary["comparisons"].items()
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if not args.output and not args.markdown_output:
        print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
