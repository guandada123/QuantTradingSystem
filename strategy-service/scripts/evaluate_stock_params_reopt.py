#!/usr/bin/env python3
"""旧个股最优参数在 2.1 语义下的重优化评估（5-6 / A5 复核清单，只读不替换）。

背景
----
`stock_vwm_params.json`（22 只）与 `stock_bbr_params.json`（21 只）是 2026-06-19
入库的旧引擎口径网格搜索结果（来源脚本缺失、无样本外记录，A5 manifest 标记为
`legacy_unverified`）。A5 复核清单要求在 `ENGINE_SEMANTICS_VERSION=2.1` 下：

1. 重跑样本内网格搜索（本脚本：受限网格 + 固定窗口，便于复现）；
2. 做一次时间切分的样本外检验（train=2023 选参，test=2024 评估）；
3. 新旧参数在同一窗口对比收益、回撤、交易次数；
4. **不自动替换**参数文件（`no_auto_replace=True`），结论只作人工复核输入。

约束
----
- 只读：不写 DB、不修改 `stock_*_params.json` / `stock_params_manifest.json`。
- 只使用当前 2.1 引擎与策略默认成本口径；网格为 `DEFAULT_PARAM_GRIDS` 的固定子集。
- 样本内/单折样本外结果不构成盈利承诺。

用法
----
  python3 scripts/evaluate_stock_params_reopt.py --from-db \\
      --output stock-params-reopt.json
  python3 scripts/evaluate_stock_params_reopt.py --bars-json bars.json \\
      --strategies vwm --output reopt-vwm.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCRIPT_PATH = Path(__file__).resolve()
_SCRIPTS_DIR = _SCRIPT_PATH.parent
_SERVICE_DIR = _SCRIPT_PATH.parent.parent  # strategy-service/
_REPO_ROOT = _SERVICE_DIR.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
if str(_SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(_SERVICE_DIR))
if str(_REPO_ROOT) not in sys.path:
    sys.path.append(str(_REPO_ROOT))

from recompute_backtest_baseline import (  # noqa: E402
    load_bars_from_db,
    load_bars_from_json,
    normalize_bars,
    slice_bars,
)

DEFAULT_INITIAL_CASH = 1_000_000.0
TRAIN_START = "20230101"
TRAIN_END = "20231231"
TEST_START = "20240101"
TEST_END = "20241231"
MIN_BARS = 30

# 受限网格：DEFAULT_PARAM_GRIDS 的子集（vwm 48 组含全部 ma_fast<ma_slow；bollinger 81 组）
VWM_GRID: dict[str, tuple[Any, ...]] = {
    "ma_fast": (3, 5, 8, 10),
    "ma_slow": (15, 20, 30, 40),
    "vol_multiplier_buy": (0.8, 1.0, 1.2),
}
BBR_GRID: dict[str, tuple[Any, ...]] = {
    "period": (15, 20, 25),
    "std_mult": (1.8, 2.0, 2.2),
    "rsi_oversold": (30, 35, 40),
    "rsi_overbought": (60, 65, 70),
}
DEFAULT_WINDOWS = {
    "train": {"start_date": TRAIN_START, "end_date": TRAIN_END},
    "test": {"start_date": TEST_START, "end_date": TEST_END},
}

_LIMITATIONS = [
    "仅单折时间切分：train=2023-01-01..2023-12-31 选参、test=2024-01-01..2024-12-31 "
    "样本外评估；daily_quote 2025 年数据仅 5 个代码有行，未做滚动多折 walk-forward。",
    "网格为受限子集（vwm 48 组、bollinger 81 组），并非全空间；选参指标为总收益"
    "（并列取成交笔数更少者）。",
    "只读评估：不修改 stock_vwm_params.json / stock_bbr_params.json / "
    "stock_params_manifest.json；A5 manifest 仍为 legacy_unverified，"
    "是否替换需人工复核并另开 PR。",
    "样本内/单折样本外结果不构成盈利承诺，不得单独作为策略收益结论外推。",
]
_NOTE = "只读重优化评估（5-6 / A5）：不自动替换个股参数文件；结论仅作人工复核输入，不是盈利承诺。"


def _round(value: Any, digits: int = 6) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def iter_param_grid(grid: dict[str, tuple[Any, ...]]) -> list[dict[str, Any]]:
    """笛卡尔积展开参数网格。"""
    keys = list(grid.keys())
    values = [list(grid[k]) for k in keys]
    return [dict(zip(keys, combo, strict=True)) for combo in itertools.product(*values)]


def extract_legacy_params(strategy: str, entry: dict[str, Any]) -> dict[str, Any]:
    """从参数文件条目中提取旧参数（vwm 平铺；bollinger 在 params 子键下）。"""
    if not isinstance(entry, dict):
        return {}
    if strategy == "vwm":
        keys = ("ma_fast", "ma_slow", "vol_multiplier_buy")
        return {k: entry[k] for k in keys if k in entry}
    if strategy == "bollinger":
        params = entry.get("params")
        if isinstance(params, dict):
            return dict(params)
        keys = ("period", "std_mult", "rsi_oversold", "rsi_overbought", "rsi_period")
        return {k: entry[k] for k in keys if k in entry}
    return {}


def _valid_grid_params(strategy: str, params: dict[str, Any]) -> bool:
    if strategy == "vwm":
        try:
            return int(params.get("ma_fast", 0)) < int(params.get("ma_slow", 0))
        except (TypeError, ValueError):
            return False
    return True


def run_params_backtest(
    bars: list[dict[str, Any]],
    ts_code: str,
    strategy: str,
    params: dict[str, Any],
    start_date: str,
    end_date: str,
    initial_cash: float,
) -> dict[str, Any]:
    """在当前 2.1 引擎上用给定参数跑一个窗口，返回指标（含 jesse_score）。"""
    from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine
    from services.holdout_eval import jesse_score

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
        strategy_params={strategy: dict(params)},
    )
    metrics = {
        "total_return": _round(getattr(result, "total_return", None)),
        "sharpe_ratio": _round(getattr(result, "sharpe_ratio", None)),
        "max_drawdown": _round(getattr(result, "max_drawdown", None)),
        "win_rate": _round(getattr(result, "win_rate", None)),
        "profit_factor": _round(getattr(result, "profit_factor", None)),
        "total_trades": int(getattr(result, "total_trades", 0) or 0),
    }
    metrics["jesse_score"] = jesse_score(metrics)
    return metrics


def _delta(new_value: Any, old_value: Any) -> float | None:
    if new_value is None or old_value is None:
        return None
    try:
        return round(float(new_value) - float(old_value), 6)
    except (TypeError, ValueError):
        return None


def reopt_verdict(
    n_evaluated: int,
    best_beats_legacy_train: int,
    best_beats_legacy_test: int,
    mean_test_best: float | None,
    mean_test_legacy: float | None,
) -> str:
    """按规则给出只读结论（不自动替换）。"""
    if n_evaluated <= 0:
        return "no_data"
    train_rate = best_beats_legacy_train / n_evaluated
    test_rate = best_beats_legacy_test / n_evaluated
    if (
        train_rate >= 0.6
        and test_rate >= 0.5
        and mean_test_best is not None
        and mean_test_legacy is not None
        and mean_test_best > mean_test_legacy
    ):
        return "reopt_candidate_needs_manual_review"
    if train_rate >= 0.5 and test_rate < 0.5:
        return "in_sample_gain_fails_out_of_sample_do_not_replace"
    return "no_clear_evidence_keep_legacy_unverified"


def _run_window(
    bars: list[dict[str, Any]],
    ts_code: str,
    strategy: str,
    params: dict[str, Any],
    window: dict[str, str],
    initial_cash: float,
) -> dict[str, Any]:
    window_bars = slice_bars(bars, window["start_date"], window["end_date"])
    if len(window_bars) < MIN_BARS:
        return {"error": f"insufficient_bars:{len(window_bars)}"}
    try:
        return run_params_backtest(
            window_bars,
            ts_code,
            strategy,
            params,
            window["start_date"],
            window["end_date"],
            initial_cash,
        )
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def evaluate_strategy_reopt(
    strategy: str,
    bars_by_code: dict[str, list[dict[str, Any]]],
    stock_params: dict[str, Any],
    grid: dict[str, tuple[Any, ...]],
    windows: dict[str, dict[str, str]],
    initial_cash: float,
) -> dict[str, Any]:
    """对单个策略的所有个股条目做 train 选参 + test 评估。"""
    candidates = [p for p in iter_param_grid(grid) if _valid_grid_params(strategy, p)]
    items: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for code in sorted(stock_params):
        entry = stock_params[code]
        legacy_params = extract_legacy_params(strategy, entry)
        if not legacy_params:
            skipped.append({"ts_code": code, "reason": "legacy_params_missing"})
            continue
        bars = normalize_bars(bars_by_code.get(code) or [])
        train_bars = slice_bars(bars, windows["train"]["start_date"], windows["train"]["end_date"])
        if len(train_bars) < MIN_BARS:
            skipped.append(
                {"ts_code": code, "reason": f"insufficient_train_bars:{len(train_bars)}"}
            )
            continue

        train_legacy = _run_window(
            bars, code, strategy, legacy_params, windows["train"], initial_cash
        )
        if "error" in train_legacy:
            skipped.append({"ts_code": code, "reason": f"train_error:{train_legacy['error']}"})
            continue
        train_default = _run_window(bars, code, strategy, {}, windows["train"], initial_cash)

        best_params: dict[str, Any] | None = None
        best_metrics: dict[str, Any] | None = None
        n_grid_evaluated = 0
        for candidate in candidates:
            m = _run_window(bars, code, strategy, candidate, windows["train"], initial_cash)
            if "error" in m:
                continue
            n_grid_evaluated += 1
            key = (m.get("total_return") or -1e18, -int(m.get("total_trades", 0) or 0))
            if best_metrics is None:
                best_params, best_metrics = candidate, m
            else:
                best_key = (
                    best_metrics.get("total_return") or -1e18,
                    -int(best_metrics.get("total_trades", 0) or 0),
                )
                if key > best_key:
                    best_params, best_metrics = candidate, m
        if best_params is None or best_metrics is None:
            skipped.append({"ts_code": code, "reason": "grid_search_all_failed"})
            continue

        train_best = best_metrics
        test_legacy = _run_window(
            bars, code, strategy, legacy_params, windows["test"], initial_cash
        )
        test_default = _run_window(bars, code, strategy, {}, windows["test"], initial_cash)
        test_best = _run_window(bars, code, strategy, best_params, windows["test"], initial_cash)

        train_legacy_ret = train_legacy.get("total_return")
        train_best_ret = train_best.get("total_return")
        test_legacy_ret = (
            test_legacy.get("total_return", None) if "error" not in test_legacy else None
        )
        test_best_ret = test_best.get("total_return", None) if "error" not in test_best else None
        test_default_ret = (
            test_default.get("total_return", None) if "error" not in test_default else None
        )
        train_default_ret = (
            train_default.get("total_return", None) if "error" not in train_default else None
        )
        items.append(
            {
                "ts_code": code,
                "strategy": strategy,
                "legacy_params": legacy_params,
                "default_params": {},
                "best_grid_params": best_params,
                "n_grid_evaluated": n_grid_evaluated,
                "train": {
                    "legacy": train_legacy,
                    "default": train_default,
                    "best": train_best,
                },
                "test": {
                    "legacy": test_legacy,
                    "default": test_default,
                    "best": test_best,
                },
                "deltas": {
                    "train_best_vs_legacy": _delta(train_best_ret, train_legacy_ret),
                    "train_legacy_vs_default": _delta(train_legacy_ret, train_default_ret),
                    "test_best_vs_legacy": _delta(test_best_ret, test_legacy_ret),
                    "test_legacy_vs_default": _delta(test_legacy_ret, test_default_ret),
                },
                "best_beats_legacy_train": bool(
                    train_best_ret is not None
                    and train_legacy_ret is not None
                    and train_best_ret > train_legacy_ret
                ),
                "best_beats_legacy_test": bool(
                    test_best_ret is not None
                    and test_legacy_ret is not None
                    and test_best_ret > test_legacy_ret
                ),
                "legacy_beats_default_train": bool(
                    train_legacy_ret is not None
                    and train_default_ret is not None
                    and train_legacy_ret > train_default_ret
                ),
            }
        )

    n = len(items)
    mean_train_legacy = _mean(items, "train", "legacy")
    mean_train_default = _mean(items, "train", "default")
    mean_train_best = _mean(items, "train", "best")
    mean_test_legacy = _mean(items, "test", "legacy")
    mean_test_default = _mean(items, "test", "default")
    mean_test_best = _mean(items, "test", "best")
    best_beats_train = sum(1 for it in items if it["best_beats_legacy_train"])
    best_beats_test = sum(1 for it in items if it["best_beats_legacy_test"])
    legacy_beats_default_train = sum(1 for it in items if it["legacy_beats_default_train"])
    return {
        "strategy": strategy,
        "n_stocks_listed": len(stock_params),
        "n_evaluated": n,
        "n_skipped": len(skipped),
        "skipped": skipped,
        "n_grid_candidates": len(candidates),
        "legacy_beats_default_train": legacy_beats_default_train,
        "best_beats_legacy_train": best_beats_train,
        "best_beats_legacy_test": best_beats_test,
        "mean_train_return": {
            "legacy": mean_train_legacy,
            "default": mean_train_default,
            "best": mean_train_best,
        },
        "mean_test_return": {
            "legacy": mean_test_legacy,
            "default": mean_test_default,
            "best": mean_test_best,
        },
        "verdict": reopt_verdict(
            n, best_beats_train, best_beats_test, mean_test_best, mean_test_legacy
        ),
        "items": items,
    }


def _mean(items: list[dict[str, Any]], split: str, variant: str) -> float | None:
    values: list[float] = []
    for it in items:
        section = (it.get(split) or {}).get(variant) or {}
        if "error" in section:
            continue
        ret = section.get("total_return")
        if ret is not None:
            values.append(float(ret))
    return _round(sum(values) / len(values)) if values else None


def build_reopt_report(
    *,
    strategies: list[str],
    strategy_reports: dict[str, dict[str, Any]],
    windows: dict[str, dict[str, str]],
    initial_cash: float,
    data_source: str,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """组装重优化评估报告（纯函数）。"""
    summary = {
        s: {
            "n_evaluated": rep["n_evaluated"],
            "n_skipped": rep["n_skipped"],
            "verdict": rep["verdict"],
            "mean_test_return": rep["mean_test_return"],
            "best_beats_legacy_train": rep["best_beats_legacy_train"],
            "best_beats_legacy_test": rep["best_beats_legacy_test"],
        }
        for s, rep in strategy_reports.items()
    }
    return {
        "report_id": "qts-stock-params-reopt-2.1",
        "generated_at": generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engine_semantics_version": "2.1",
        "data_source": data_source,
        "windows": windows,
        "initial_cash": float(initial_cash),
        "strategies": strategies,
        "no_auto_replace": True,
        "note": _NOTE,
        "summary": summary,
        "reports": strategy_reports,
        "limitations": list(_LIMITATIONS),
    }


def format_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# 旧个股参数重优化评估（2.1 语义，只读）")
    lines.append("")
    windows = report.get("windows", {})
    lines.append(f"- 生成时间：{report.get('generated_at')}")
    lines.append(f"- 数据源：{report.get('data_source')}")
    lines.append(
        f"- 训练窗：{windows.get('train', {}).get('start_date')}.."
        f"{windows.get('train', {}).get('end_date')}；测试窗："
        f"{windows.get('test', {}).get('start_date')}..{windows.get('test', {}).get('end_date')}"
    )
    lines.append(f"- no_auto_replace：{report.get('no_auto_replace')}")
    lines.append("")
    lines.append(
        "| 策略 | 评估只数 | 跳过 | 平均test旧参数 | 平均test默认 | 平均test寻优 | "
        "寻优胜旧(train) | 寻优胜旧(test) | verdict |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for s, agg in report.get("summary", {}).items():
        mt = agg.get("mean_test_return", {})
        lines.append(
            f"| {s} | {agg.get('n_evaluated')} | {agg.get('n_skipped')} | "
            f"{mt.get('legacy')} | {mt.get('default')} | {mt.get('best')} | "
            f"{agg.get('best_beats_legacy_train')} | {agg.get('best_beats_legacy_test')} | "
            f"{agg.get('verdict')} |"
        )
    lines.append("")
    lines.append("## 限制")
    lines.append("")
    for lim in report.get("limitations", []):
        lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)


def _load_stock_params_files() -> dict[str, dict[str, Any]]:
    params_dir = _SERVICE_DIR / "services"
    out: dict[str, dict[str, Any]] = {}
    for strategy, filename in (
        ("vwm", "stock_vwm_params.json"),
        ("bollinger", "stock_bbr_params.json"),
    ):
        path = params_dir / filename
        out[strategy] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="旧个股参数重优化评估（2.1，只读不替换）")
    parser.add_argument("--bars-json", default="", help="离线行情 JSON {ts_code: [bars]}")
    parser.add_argument("--from-db", action="store_true", help="只读查询 daily_quote")
    parser.add_argument("--strategies", default="vwm,bollinger")
    parser.add_argument("--train-start", default=TRAIN_START)
    parser.add_argument("--train-end", default=TRAIN_END)
    parser.add_argument("--test-start", default=TEST_START)
    parser.add_argument("--test-end", default=TEST_END)
    parser.add_argument("--initial-cash", type=float, default=DEFAULT_INITIAL_CASH)
    parser.add_argument("--output", default="")
    parser.add_argument("--markdown-output", default="")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if not args.bars_json and not args.from_db:
        parser.error("需要 --bars-json 或 --from-db 之一")

    strategies = [s.strip() for s in args.strategies.split(",") if s.strip()]
    windows = {
        "train": {
            "start_date": str(args.train_start).replace("-", ""),
            "end_date": str(args.train_end).replace("-", ""),
        },
        "test": {
            "start_date": str(args.test_start).replace("-", ""),
            "end_date": str(args.test_end).replace("-", ""),
        },
    }
    stock_params = _load_stock_params_files()
    grids = {"vwm": VWM_GRID, "bollinger": BBR_GRID}
    codes: list[str] = []
    for s in strategies:
        for code in stock_params.get(s, {}):
            if code not in codes:
                codes.append(code)

    if args.bars_json:
        raw_bars = load_bars_from_json(args.bars_json)
        data_source = f"bars-json:{args.bars_json}"
    else:
        raw_bars = load_bars_from_db(
            codes,
            min(windows["train"]["start_date"], windows["test"]["start_date"]),
            max(windows["train"]["end_date"], windows["test"]["end_date"]),
        )
        data_source = "postgres:quant_trading.daily_quote(read_only)"
    bars_by_code = {
        code: slice_bars(
            raw_bars.get(code) or [],
            min(windows["train"]["start_date"], windows["test"]["start_date"]),
            max(windows["train"]["end_date"], windows["test"]["end_date"]),
        )
        for code in codes
    }

    strategy_reports: dict[str, dict[str, Any]] = {}
    for s in strategies:
        if s not in grids:
            strategy_reports[s] = {
                "strategy": s,
                "n_stocks_listed": 0,
                "n_evaluated": 0,
                "n_skipped": 0,
                "skipped": [],
                "n_grid_candidates": 0,
                "legacy_beats_default_train": 0,
                "best_beats_legacy_train": 0,
                "best_beats_legacy_test": 0,
                "mean_train_return": {"legacy": None, "default": None, "best": None},
                "mean_test_return": {"legacy": None, "default": None, "best": None},
                "verdict": "unsupported_strategy",
                "items": [],
            }
            continue
        strategy_reports[s] = evaluate_strategy_reopt(
            s,
            bars_by_code,
            stock_params.get(s, {}),
            grids[s],
            windows,
            args.initial_cash,
        )

    report = build_reopt_report(
        strategies=strategies,
        strategy_reports=strategy_reports,
        windows=windows,
        initial_cash=args.initial_cash,
        data_source=data_source,
    )
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if args.markdown_output:
        Path(args.markdown_output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.markdown_output).write_text(format_markdown(report), encoding="utf-8")
    print(
        json.dumps(
            {
                "no_auto_replace": report["no_auto_replace"],
                "summary": {
                    s: {
                        "n_evaluated": rep["n_evaluated"],
                        "n_skipped": rep["n_skipped"],
                        "mean_test_return": rep["mean_test_return"],
                        "best_beats_legacy_train": rep["best_beats_legacy_train"],
                        "best_beats_legacy_test": rep["best_beats_legacy_test"],
                        "verdict": rep["verdict"],
                    }
                    for s, rep in strategy_reports.items()
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
