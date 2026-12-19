"""回测交易统计：bootstrap 95%CI 与 Monte Carlo 路径分布（3-4，2026-12-19）。

- 输入：已实现交易（SELL 记录的 pnl）——与 `performance_calc` 的 total_trades / win_rate 同口径。
- **n < 2 返回 None**（样本不足不硬造区间）。
- **固定随机种子与重采样次数**：同输入同参数结果可复现（stdlib `random.Random(seed)`）。
- 95% CI 是「交易样本重采样 / 重排」的统计区间，**不是盈利承诺**；样本量小（如 < 30 笔）
  时区间很宽，必须结合 `trades_analyzed` 解读。
"""

from __future__ import annotations

import random
from typing import Any

DEFAULT_SEED = 42
DEFAULT_N_RESAMPLES = 2000
DEFAULT_N_SIMULATIONS = 2000
DEFAULT_CONFIDENCE = 0.95
_DISCLAIMER = (
    "95% CI 为交易样本重采样/重排的统计区间，不是盈利承诺；"
    "样本量小时区间不可靠，须结合 trades_analyzed 解读"
)


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def extract_realized_pnls(trades: list[Any] | None) -> list[float]:
    """提取已实现盈亏（仅 SELL / 卖出 记录），与绩效统计口径一致。"""
    out: list[float] = []
    for trade in trades or []:
        direction = str(_field(trade, "direction", "") or "").upper()
        if direction not in ("SELL", "卖出"):
            continue
        try:
            out.append(float(_field(trade, "pnl", 0.0) or 0.0))
        except (TypeError, ValueError):
            continue
    return out


def _percentile(sorted_values: list[float], q: float) -> float:
    """线性插值分位数（q ∈ [0,1]）。"""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac


def bootstrap_trade_stats(
    pnls: list[float],
    *,
    n_resamples: int = DEFAULT_N_RESAMPLES,
    seed: int = DEFAULT_SEED,
    confidence: float = DEFAULT_CONFIDENCE,
) -> dict[str, Any] | None:
    """对交易盈亏做有放回重采样，给出 expectancy / win_rate 的 95% 百分位 CI。"""
    n = len(pnls)
    if n < 2:
        return None
    rng = random.Random(seed)  # noqa: S311 — 统计重采样，非加密用途；固定种子保证可复现
    alpha = (1.0 - confidence) / 2.0
    means: list[float] = []
    win_rates: list[float] = []
    for _ in range(n_resamples):
        sample = [pnls[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
        win_rates.append(sum(1 for x in sample if x > 0) / n)
    means.sort()
    win_rates.sort()
    mean_pnl = sum(pnls) / n
    win_rate = sum(1 for x in pnls if x > 0) / n
    return {
        "n_trades": n,
        "n_resamples": n_resamples,
        "seed": seed,
        "confidence": confidence,
        "expectancy": {
            "point": round(mean_pnl, 4),
            "mean": round(sum(means) / n_resamples, 4),
            "ci95": [round(_percentile(means, alpha), 4), round(_percentile(means, 1 - alpha), 4)],
        },
        "win_rate": {
            "point": round(win_rate, 4),
            "mean": round(sum(win_rates) / n_resamples, 4),
            "ci95": [
                round(_percentile(win_rates, alpha), 4),
                round(_percentile(win_rates, 1 - alpha), 4),
            ],
        },
    }


def monte_carlo_trade_paths(
    pnls: list[float],
    *,
    n_simulations: int = DEFAULT_N_SIMULATIONS,
    seed: int = DEFAULT_SEED,
    confidence: float = DEFAULT_CONFIDENCE,
) -> dict[str, Any] | None:
    """随机重排（有放回抽样）交易顺序，模拟累计盈亏与最大回撤的分布。"""
    n = len(pnls)
    if n < 2:
        return None
    rng = random.Random(seed)  # noqa: S311 — 统计重采样，非加密用途；固定种子保证可复现
    alpha = (1.0 - confidence) / 2.0
    total_pnls: list[float] = []
    max_drawdowns: list[float] = []
    loss_paths = 0
    for _ in range(n_simulations):
        cumulative = 0.0
        peak = 0.0
        max_dd = 0.0
        for _ in range(n):
            cumulative += pnls[rng.randrange(n)]
            peak = max(peak, cumulative)
            drawdown = peak - cumulative
            max_dd = max(max_dd, drawdown)
        total_pnls.append(cumulative)
        max_drawdowns.append(max_dd)
        if cumulative < 0:
            loss_paths += 1
    total_sorted = sorted(total_pnls)
    dd_sorted = sorted(max_drawdowns)
    return {
        "n_trades": n,
        "n_simulations": n_simulations,
        "seed": seed,
        "confidence": confidence,
        "total_pnl": {
            "mean": round(sum(total_pnls) / n_simulations, 4),
            "ci95": [
                round(_percentile(total_sorted, alpha), 4),
                round(_percentile(total_sorted, 1 - alpha), 4),
            ],
        },
        "max_drawdown_pnl": {
            "mean": round(sum(max_drawdowns) / n_simulations, 4),
            "ci95": [
                round(_percentile(dd_sorted, alpha), 4),
                round(_percentile(dd_sorted, 1 - alpha), 4),
            ],
        },
        "prob_loss": round(loss_paths / n_simulations, 4),
    }


def summarize_trade_statistics(
    trades: list[Any] | None,
    *,
    seed: int = DEFAULT_SEED,
    n_resamples: int = DEFAULT_N_RESAMPLES,
    n_simulations: int = DEFAULT_N_SIMULATIONS,
    confidence: float = DEFAULT_CONFIDENCE,
) -> dict[str, Any]:
    """汇总一次回测的交易统计（写入回测报告 / backtest_details）。"""
    pnls = extract_realized_pnls(trades)
    return {
        "trades_analyzed": len(pnls),
        "bootstrap": bootstrap_trade_stats(
            pnls, n_resamples=n_resamples, seed=seed, confidence=confidence
        ),
        "monte_carlo": monte_carlo_trade_paths(
            pnls, n_simulations=n_simulations, seed=seed, confidence=confidence
        ),
        "disclaimer": _DISCLAIMER,
    }
