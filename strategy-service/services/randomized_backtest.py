"""随机化回测（4-4，2026-12-19）—— 随机标的 × 随机起止窗口的稳健性检查。

目的：暴露「挑区间/挑标的」带来的乐观偏差——固定区间回测成绩可能只是选到了最顺的
那段行情。本模块在给定行情池里**固定随机种子**抽样若干窗口，逐个跑 A2/A3 口径的
V2 回测引擎，汇总收益/回撤的分布区间（p05 / median / p95 / min / max / 正收益占比）。

边界（写入报告 `note`）：
- **随机抽样不足以替代 walk-forward**：只用于稳健性区间与挑区间检验；
- **结果必须带样本口径**：seed / n_samples / window_bars / universe（可用标的数与窗口数）；
- 引擎口径沿用 `BacktestConfig` 默认（T+1、涨跌停、停牌护栏、成本模型），
  默认 `initial_cash=100000`、`position_size=1.0`、单标的单策略逐一运行。
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from typing import Any

DEFAULT_SEED = 42
DEFAULT_N_SAMPLES = 10
DEFAULT_WINDOW_BARS = 120
DEFAULT_INITIAL_CASH = 100000.0
_NOTE = (
    "随机化抽样（随机标的×随机起止窗口）仅用于稳健性区间与挑区间检验，不替代 walk-forward；"
    "结果必须带样本口径（seed/n_samples/window_bars/universe）解读，不是盈利承诺"
)


def _percentile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac


def _dates_of(bars: list[dict[str, Any]]) -> list[str]:
    return [str(bar.get("trade_date") or "") for bar in bars]


def sample_random_windows(
    available_dates: list[str],
    *,
    window_bars: int,
    n_samples: int,
    seed: int = DEFAULT_SEED,
) -> list[dict[str, Any]]:
    """从可用交易日序列里抽不重复的等长窗口（起止索引与日期），固定种子可复现。"""
    n_dates = len(available_dates)
    if window_bars < 1 or n_samples < 1 or n_dates < window_bars:
        return []
    max_start = n_dates - window_bars
    possible = max_start + 1
    k = min(n_samples, possible)
    rng = random.Random(seed)  # noqa: S311 — 抽样非加密用途；固定种子保证可复现
    starts = sorted(rng.sample(range(possible), k))
    return [
        {
            "start_idx": start,
            "end_idx": start + window_bars - 1,
            "start_date": available_dates[start],
            "end_date": available_dates[start + window_bars - 1],
            "window_bars": window_bars,
        }
        for start in starts
    ]


def _default_runner(
    ts_code: str,
    strategy: str,
    window: list[dict[str, Any]],
    initial_cash: float,
) -> dict[str, Any]:
    from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine

    first_date = str(window[0].get("trade_date") or "20200101").replace("-", "")
    last_date = str(window[-1].get("trade_date") or "20201231").replace("-", "")
    cfg = BacktestConfig(
        ts_codes=[ts_code],
        strategies=[strategy],
        start_date=first_date,
        end_date=last_date,
        initial_cash=initial_cash,
        position_size=1.0,
        max_positions=1,
    )
    engine = EnhancedBacktestEngine(cfg)
    result = engine.run(data={ts_code: window}, benchmark_data=[], strategy_params={strategy: {}})
    return {
        "total_return": float(result.total_return),
        "max_drawdown": float(result.max_drawdown),
        "win_rate": float(result.win_rate),
        "total_trades": int(result.total_trades),
    }


def run_randomized_backtest(
    data_by_code: dict[str, list[dict[str, Any]]],
    strategies: list[str],
    *,
    n_samples: int = DEFAULT_N_SAMPLES,
    window_bars: int = DEFAULT_WINDOW_BARS,
    seed: int = DEFAULT_SEED,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    runner: Callable[[str, str, list[dict[str, Any]], float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """随机抽样并回测，返回逐样本记录与按策略汇总的稳健性区间。"""
    run_fn = runner or _default_runner
    strategy_list = [str(s) for s in (strategies or []) if str(s).strip()]
    eligible_codes = sorted(
        code
        for code, bars in (data_by_code or {}).items()
        if isinstance(bars, list) and len(bars) >= window_bars and window_bars >= 1
    )
    report: dict[str, Any] = {
        "seed": seed,
        "n_samples_requested": n_samples,
        "n_samples": 0,
        "window_bars": window_bars,
        "strategies": strategy_list,
        "universe": {
            "codes_total": len(data_by_code or {}),
            "codes_eligible": len(eligible_codes),
            "windows_per_code": max(
                0, (len(data_by_code.get(eligible_codes[0], [])) - window_bars + 1)
            )
            if eligible_codes
            else 0,
        },
        "samples": [],
        "summary": {},
        "note": _NOTE,
    }
    if not eligible_codes or not strategy_list or n_samples < 1 or window_bars < 1:
        return report

    rng = random.Random(seed)  # noqa: S311 — 抽样非加密用途；固定种子保证可复现
    records: list[dict[str, Any]] = []
    for sample_idx in range(n_samples):
        ts_code = rng.choice(eligible_codes)
        bars = data_by_code[ts_code]
        dates = _dates_of(bars)
        max_start = len(bars) - window_bars
        start_idx = rng.randint(0, max_start)
        end_idx = start_idx + window_bars - 1
        window = bars[start_idx : end_idx + 1]
        for strategy in strategy_list:
            metrics = run_fn(ts_code, strategy, window, initial_cash) or {}
            records.append(
                {
                    "sample": sample_idx,
                    "ts_code": ts_code,
                    "start_date": dates[start_idx],
                    "end_date": dates[end_idx],
                    "strategy": strategy,
                    "total_return": float(metrics.get("total_return", 0.0) or 0.0),
                    "max_drawdown": float(metrics.get("max_drawdown", 0.0) or 0.0),
                    "win_rate": float(metrics.get("win_rate", 0.0) or 0.0),
                    "total_trades": int(metrics.get("total_trades", 0) or 0),
                }
            )
    report["samples"] = records
    report["n_samples"] = n_samples

    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(str(record["strategy"]), []).append(record)
    summary: dict[str, Any] = {}
    for strategy, items in sorted(grouped.items()):
        returns = sorted(float(item["total_return"]) for item in items)
        drawdowns = [float(item["max_drawdown"]) for item in items]
        win_rates = [float(item["win_rate"]) for item in items]
        trades = [int(item["total_trades"]) for item in items]
        n = len(returns)
        mean_return = sum(returns) / n
        variance = sum((r - mean_return) ** 2 for r in returns) / n
        summary[strategy] = {
            "n": n,
            "mean_total_return": round(mean_return, 6),
            "median_total_return": round(_percentile(returns, 0.5), 6),
            "p05_total_return": round(_percentile(returns, 0.05), 6),
            "p95_total_return": round(_percentile(returns, 0.95), 6),
            "min_total_return": round(returns[0], 6),
            "max_total_return": round(returns[-1], 6),
            "std_total_return": round(math.sqrt(variance), 6),
            "positive_rate": round(sum(1 for r in returns if r > 0) / n, 4),
            "mean_max_drawdown": round(sum(drawdowns) / n, 6),
            "mean_win_rate": round(sum(win_rates) / n, 6),
            "mean_total_trades": round(sum(trades) / n, 4),
        }
    report["summary"] = summary
    return report
