"""5-3：策略生命周期状态机（active/watch/probation/retire，只读提示）测试。"""

from __future__ import annotations

import pytest
from services.strategy_lifecycle import (
    STATUSES,
    LifecycleThresholds,
    build_lifecycle_report,
    evaluate_strategy_lifecycle,
)


def _metrics(**overrides):
    base = {"n": 100, "avg_adjusted_return": 0.01, "win_rate": 0.55, "max_drawdown": 0.08}
    base.update(overrides)
    return base


def test_active_watch_probation_retire_transitions():
    active = evaluate_strategy_lifecycle(_metrics(), strategy_name="s1")
    assert active["status"] == "active"
    assert active["read_only"] is True and active["auto_delist"] is False
    assert "只读提示" in active["note"]

    weak = evaluate_strategy_lifecycle(_metrics(avg_adjusted_return=0.0, win_rate=0.48))
    assert weak["status"] == "watch"
    assert weak["changed"] is True

    low_sample = evaluate_strategy_lifecycle(_metrics(n=12, avg_adjusted_return=0.05))
    assert low_sample["status"] == "probation"
    assert "样本不足" in low_sample["reasons"][0]

    retire = evaluate_strategy_lifecycle(_metrics(avg_adjusted_return=-0.01, win_rate=0.35))
    assert retire["status"] == "retire"
    assert retire["action"] == "suggest_retire"
    assert retire["auto_delist"] is False

    dd_retire = evaluate_strategy_lifecycle(_metrics(max_drawdown=0.30))
    assert dd_retire["status"] == "retire"


@pytest.mark.parametrize(
    "bad",
    [None, {}, {"n": 100}, {"n": 100, "avg_adjusted_return": 0.1, "win_rate": 1.5}, {"n": -1}],
)
def test_missing_or_invalid_metrics_fail_safe_probation(bad):
    result = evaluate_strategy_lifecycle(bad)
    assert result["status"] == "probation"
    assert result["auto_delist"] is False
    assert "fail-safe" in result["reasons"][0]


def test_watch_hysteresis_requires_stronger_evidence_to_upgrade():
    borderline = _metrics(avg_adjusted_return=0.002, win_rate=0.505, max_drawdown=0.10)
    # 从 None 看满足 active（>0 & win≥0.5 & dd≤0.15）
    assert evaluate_strategy_lifecycle(borderline)["status"] == "active"
    # 但 prev=watch 时未达升级门槛（avg>0.005 且 win≥0.52）→ 留在 watch
    held = evaluate_strategy_lifecycle(borderline, prev_status="watch")
    assert held["status"] == "watch"
    assert held["action"] == "hold"
    assert "迟滞" in held["reasons"][0]
    upgraded = evaluate_strategy_lifecycle(
        _metrics(avg_adjusted_return=0.01, win_rate=0.55), prev_status="watch"
    )
    assert upgraded["status"] == "active"
    assert upgraded["action"] == "promote"


def test_thresholds_override_and_report_aggregation():
    custom = LifecycleThresholds(min_samples=5, retire_max_drawdown=0.50)
    assert evaluate_strategy_lifecycle(_metrics(n=6), thresholds=custom)["status"] == "active"

    report = build_lifecycle_report(
        [
            {"name": "a", "metrics": _metrics(), "prev_status": "watch"},
            {"name": "b", "metrics": _metrics(n=5), "prev_status": "probation"},
            {"name": "c", "metrics": _metrics(avg_adjusted_return=-0.02, win_rate=0.30)},
            {"name": "d", "metrics": {}},
        ]
    )
    assert report["total"] == 4
    assert report["status_counts"] == {"active": 1, "watch": 0, "probation": 2, "retire": 1}
    assert report["read_only"] is True and report["auto_delist"] is False
    assert len(report["decisions"]) == 4
    assert set(report["status_counts"]) == set(STATUSES)
    transitions = {t["strategy_name"]: t for t in report["transitions"]}
    assert "b" not in transitions  # prev=probation 且仍 probation → 无变化
    by_name = {d["strategy_name"]: d for d in report["decisions"]}
    assert by_name["b"]["status"] == "probation"
    assert transitions["a"]["from"] == "watch" and transitions["a"]["to"] == "active"
