"""holdout 保留段 + jesse_score（5-5，2026-12-19）。

`split_holdout`：**默认关闭（enabled=False）**，需显式 `enabled=True` 才切分；支持按比例
（`holdout_ratio`，最后 N 根为保留段）或显式 `holdout_start_date`（该日起为保留段）。

`jesse_score`（0–100，全部可解释；缺失/非法指标返回 None）：
  score = 35 × clip(total_return / 0.30, 0, 1)
        + 20 × clip((win_rate − 0.30) / 0.40, 0, 1)
        + 20 × clip((profit_factor − 1.0) / 1.5, 0, 1)
        + 25 × clip(1 − max_drawdown / 0.25, 0, 1)
  —— 收益 35 分、胜率 20 分、盈亏比 20 分、回撤 25 分；不改变任何回测引擎口径。

`evaluate_holdout`：对比训练段与保留段的 jesse_score：
  gap = train − holdout；保留段分数 < 40 或 gap > 25 → `overfit_suspected`；
  10 < gap ≤ 25 → `degraded_in_holdout`；否则 `holdout_consistent`；
  指标缺失 → `insufficient_metrics`（不硬下结论，不把该分数当盈利承诺）。
"""

from __future__ import annotations

from typing import Any

TRAIN_RETURN_FULL_SCORE = 0.30
MIN_WIN_RATE = 0.30
WIN_RATE_RANGE = 0.40
MIN_PROFIT_FACTOR = 1.0
PROFIT_FACTOR_RANGE = 1.5
FULL_DRAWDOWN = 0.25
OVERFIT_MIN_GAP = 25.0
DEGRADED_MIN_GAP = 10.0
HOLDOUT_MIN_SCORE = 40.0
_FORMULA = (
    "35*clip(total_return/0.30) + 20*clip((win_rate-0.30)/0.40) "
    "+ 20*clip((profit_factor-1.0)/1.5) + 25*clip(1-max_drawdown/0.25)"
)
_NOTE = "holdout 默认关闭需显式开启；jesse_score 为可解释打分，不构成盈利承诺"


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _date_str(bar: dict[str, Any]) -> str:
    return str(bar.get("trade_date") or "").replace("-", "")


def split_holdout(
    bars: list[dict[str, Any]] | None,
    *,
    enabled: bool = False,
    holdout_ratio: float = 0.20,
    holdout_start_date: str | None = None,
) -> dict[str, Any]:
    """切分训练段/保留段；默认关闭，需显式 enabled=True。"""
    rows = [b for b in (bars or []) if isinstance(b, dict)]
    rows_sorted = sorted(rows, key=_date_str)
    if not enabled:
        return {
            "enabled": False,
            "train_bars": rows_sorted,
            "holdout_bars": [],
            "train_count": len(rows_sorted),
            "holdout_count": 0,
            "holdout_start": None,
            "note": "holdout 默认关闭（enabled=False）；未切分，未启用保留段评估。需显式 enabled=True",
        }
    if len(rows_sorted) < 2:
        raise ValueError("启用 holdout 至少需要 2 根 bar")
    if holdout_start_date:
        start = str(holdout_start_date).replace("-", "")
        train = [b for b in rows_sorted if _date_str(b) < start]
        holdout = [b for b in rows_sorted if _date_str(b) >= start]
        if not train or not holdout:
            raise ValueError(f"holdout_start_date={holdout_start_date} 使训练段或保留段为空")
        split_index = len(train)
        actual_ratio = round(len(holdout) / len(rows_sorted), 6)
        holdout_start = _date_str(holdout[0])
    else:
        if not (0.0 < holdout_ratio < 1.0):
            raise ValueError("holdout_ratio 必须在 (0, 1) 之间")
        holdout_count = max(1, int(round(len(rows_sorted) * holdout_ratio)))
        if holdout_count >= len(rows_sorted):
            raise ValueError("holdout_ratio 过大：训练段为空")
        split_index = len(rows_sorted) - holdout_count
        train = rows_sorted[:split_index]
        holdout = rows_sorted[split_index:]
        actual_ratio = round(len(holdout) / len(rows_sorted), 6)
        holdout_start = _date_str(holdout[0])
    return {
        "enabled": True,
        "train_bars": train,
        "holdout_bars": holdout,
        "train_count": len(train),
        "holdout_count": len(holdout),
        "split_index": split_index,
        "holdout_ratio_actual": actual_ratio,
        "holdout_start": holdout_start,
        "note": "holdout 已启用：保留段不参与调参，仅用于评分对照",
    }


def explain_jesse_score(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    """返回 jesse_score 拆解；缺失/非法指标返回 None。"""
    data = metrics if isinstance(metrics, dict) else {}
    total_return = _num(data.get("total_return"))
    win_rate = _num(data.get("win_rate"))
    profit_factor = _num(data.get("profit_factor"))
    max_drawdown = _num(data.get("max_drawdown"))
    if total_return is None or win_rate is None or profit_factor is None or max_drawdown is None:
        return None
    if not (0.0 <= win_rate <= 1.0) or max_drawdown < 0 or profit_factor < 0:
        return None
    components = {
        "profitability": round(35.0 * _clip(total_return / TRAIN_RETURN_FULL_SCORE), 4),
        "consistency": round(20.0 * _clip((win_rate - MIN_WIN_RATE) / WIN_RATE_RANGE), 4),
        "profit_factor": round(
            20.0 * _clip((profit_factor - MIN_PROFIT_FACTOR) / PROFIT_FACTOR_RANGE), 4
        ),
        "drawdown_control": round(25.0 * _clip(1.0 - max_drawdown / FULL_DRAWDOWN), 4),
    }
    score = round(sum(components.values()), 2)
    return {
        "score": score,
        "components": components,
        "formula": _FORMULA,
        "inputs": {
            "total_return": total_return,
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "max_drawdown": max_drawdown,
        },
        "note": _NOTE,
    }


def jesse_score(metrics: dict[str, Any] | None) -> float | None:
    """jesse_score（0–100）；缺失/非法指标返回 None。"""
    detail = explain_jesse_score(metrics)
    return None if detail is None else float(detail["score"])


def evaluate_holdout(
    train_metrics: dict[str, Any] | None,
    holdout_metrics: dict[str, Any] | None,
    *,
    overfit_min_gap: float = OVERFIT_MIN_GAP,
    degraded_min_gap: float = DEGRADED_MIN_GAP,
    holdout_min_score: float = HOLDOUT_MIN_SCORE,
) -> dict[str, Any]:
    """对比训练/保留段 jesse_score，输出是否疑似过拟合的只读结论。"""
    train_detail = explain_jesse_score(train_metrics)
    holdout_detail = explain_jesse_score(holdout_metrics)
    if train_detail is None or holdout_detail is None:
        return {
            "train_score": None if train_detail is None else train_detail["score"],
            "holdout_score": None if holdout_detail is None else holdout_detail["score"],
            "gap": None,
            "verdict": "insufficient_metrics",
            "train_detail": train_detail,
            "holdout_detail": holdout_detail,
            "note": "指标缺失/非法，无法评估 holdout 一致性（不硬下结论）",
        }
    gap = round(train_detail["score"] - holdout_detail["score"], 2)
    if holdout_detail["score"] < holdout_min_score or gap > overfit_min_gap:
        verdict = "overfit_suspected"
    elif gap > degraded_min_gap:
        verdict = "degraded_in_holdout"
    else:
        verdict = "holdout_consistent"
    return {
        "train_score": train_detail["score"],
        "holdout_score": holdout_detail["score"],
        "gap": gap,
        "verdict": verdict,
        "train_detail": train_detail,
        "holdout_detail": holdout_detail,
        "note": "holdout 对照仅为样本内稳健性提示，不是盈利承诺；需配合 walk-forward/前瞻验证",
    }
