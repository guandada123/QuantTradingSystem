"""5-5：holdout 保留段 + jesse_score 测试。"""

from __future__ import annotations

import pytest
from services.holdout_eval import (
    evaluate_holdout,
    explain_jesse_score,
    jesse_score,
    split_holdout,
)


def _bars(n: int) -> list[dict]:
    return [
        {"trade_date": f"2026{1 + i // 28:02d}{1 + i % 28:02d}", "close": 10.0 + i}
        for i in range(n)
    ]


def _metrics(**overrides):
    base = {
        "total_return": 0.30,
        "win_rate": 0.70,
        "profit_factor": 2.5,
        "max_drawdown": 0.0,
    }
    base.update(overrides)
    return base


def test_split_holdout_disabled_by_default():
    bars = _bars(20)
    result = split_holdout(bars)
    assert result["enabled"] is False
    assert result["train_count"] == 20
    assert result["holdout_count"] == 0
    assert result["holdout_bars"] == []
    assert result["holdout_start"] is None
    assert "默认关闭" in result["note"]


def test_split_holdout_ratio_and_explicit_date():
    bars = _bars(20)
    by_ratio = split_holdout(bars, enabled=True, holdout_ratio=0.25)
    assert by_ratio["enabled"] is True
    assert by_ratio["holdout_count"] == 5
    assert by_ratio["train_count"] == 15
    assert by_ratio["holdout_start"] == by_ratio["holdout_bars"][0]["trade_date"]
    assert by_ratio["holdout_bars"][-1] == bars[-1]
    assert by_ratio["split_index"] == 15

    start = bars[12]["trade_date"]
    by_date = split_holdout(bars, enabled=True, holdout_start_date=start)
    assert by_date["train_count"] == 12
    assert by_date["holdout_count"] == 8
    assert by_date["holdout_start"] == start

    with pytest.raises(ValueError):
        split_holdout(bars, enabled=True, holdout_ratio=0.0)
    with pytest.raises(ValueError):
        split_holdout(bars, enabled=True, holdout_ratio=1.0)
    with pytest.raises(ValueError):
        split_holdout(bars, enabled=True, holdout_start_date=bars[0]["trade_date"])
    with pytest.raises(ValueError):
        split_holdout([bars[0]], enabled=True)


def test_jesse_score_formula_bounds_and_explainability():
    perfect = explain_jesse_score(_metrics())
    assert perfect is not None
    assert perfect["score"] == 100.0
    assert set(perfect["components"]) == {
        "profitability",
        "consistency",
        "profit_factor",
        "drawdown_control",
    }
    assert perfect["components"]["profitability"] == 35.0
    assert "clip" in perfect["formula"]

    zero = jesse_score(
        {
            "total_return": 0.0,
            "win_rate": 0.30,
            "profit_factor": 1.0,
            "max_drawdown": 0.25,
        }
    )
    assert zero == 0.0

    mid = jesse_score(
        {
            "total_return": 0.15,
            "win_rate": 0.50,
            "profit_factor": 1.75,
            "max_drawdown": 0.125,
        }
    )
    # 17.5 + 10 + 10 + 12.5 = 50
    assert mid == 50.0

    over = jesse_score(
        _metrics(total_return=2.0, win_rate=1.0, profit_factor=99.0, max_drawdown=0.0)
    )
    assert over == 100.0
    under = jesse_score(
        _metrics(total_return=-0.5, win_rate=0.1, profit_factor=0.5, max_drawdown=0.9)
    )
    assert under == 0.0
    assert jesse_score(None) is None
    assert jesse_score({"total_return": 0.1}) is None
    assert jesse_score(_metrics(win_rate=1.5)) is None
    assert jesse_score(_metrics(max_drawdown=-0.1)) is None


def test_evaluate_holdout_verdicts():
    consistent = evaluate_holdout(_metrics(), _metrics(total_return=0.27, win_rate=0.68))
    assert consistent["verdict"] == "holdout_consistent"
    assert consistent["gap"] < 10

    # holdout_score = 28 + 16 + 14 + 20 = 78，gap = 22 ∈ (10, 25] 且 >= 40 → degraded_in_holdout
    degraded = evaluate_holdout(
        _metrics(),
        _metrics(total_return=0.24, win_rate=0.62, profit_factor=2.05, max_drawdown=0.05),
    )
    assert degraded["holdout_score"] == 78.0
    assert degraded["gap"] == 22.0
    assert degraded["verdict"] == "degraded_in_holdout"

    overfit = evaluate_holdout(
        _metrics(), _metrics(total_return=0.05, win_rate=0.45, profit_factor=1.2, max_drawdown=0.15)
    )
    assert overfit["verdict"] == "overfit_suspected"
    assert overfit["gap"] > 25

    missing = evaluate_holdout(_metrics(), {"total_return": 0.1})
    assert missing["verdict"] == "insufficient_metrics"
    assert missing["holdout_score"] is None
