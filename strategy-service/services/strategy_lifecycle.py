"""策略生命周期状态机（5-3，2026-12-19）—— **只读提示，不自动下线**。

状态：`active`（正常） / `watch`（观察） / `probation`（试用/样本不足） / `retire`（建议退役）。

默认阈值（`LifecycleThresholds`，全部可解释、可覆盖）：
- `min_samples = 30`：样本不足 → `probation`（不因低样本判死）；
- active：`n ≥ 30` 且 `avg_adjusted_return > 0` 且 `win_rate ≥ 0.50` 且 `max_drawdown ≤ 0.15`；
- watch：`avg_adjusted_return ≤ 0` 或 `win_rate < 0.45` 或 `max_drawdown > 0.15`（但未达退役）；
- retire（建议）：`avg_adjusted_return ≤ 0` 且 `win_rate < 0.40`，或 `max_drawdown > 0.25`；
- **迟滞**：`watch → active` 需更强证据（`avg_adjusted_return > 0.005` 且 `win_rate ≥ 0.52`），
  避免阈值附近来回抖动；
- 指标缺失/非法 → fail-safe 落 `probation`（不推断、不退役）。

**硬约束**：`read_only=True`、`auto_delist=False`；`retire` 只是建议，必须人工复核后另行操作，
本模块不修改任何策略状态或交易配置。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

STATUSES = ("active", "watch", "probation", "retire")
_NOTE = "只读提示：不自动下线/不禁用策略；retire 仅为建议，需人工复核后另行操作"


@dataclass(frozen=True)
class LifecycleThresholds:
    min_samples: int = 30
    active_min_win_rate: float = 0.50
    active_max_drawdown: float = 0.15
    watch_min_win_rate: float = 0.45
    retire_max_win_rate: float = 0.40
    retire_max_drawdown: float = 0.25
    upgrade_min_return: float = 0.005
    upgrade_min_win_rate: float = 0.52


DEFAULT_THRESHOLDS = LifecycleThresholds()


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    num = _num(value)
    if num is None or num < 0 or int(num) != num:
        return None
    return int(num)


def evaluate_strategy_lifecycle(
    metrics: dict[str, Any] | None,
    *,
    prev_status: str | None = None,
    thresholds: LifecycleThresholds | None = None,
    strategy_name: str | None = None,
) -> dict[str, Any]:
    """根据策略绩效指标给出生命周期状态（只读建议）。"""
    th = thresholds or DEFAULT_THRESHOLDS
    data = metrics if isinstance(metrics, dict) else {}
    prev = prev_status if prev_status in STATUSES else None
    n = _int(data.get("n"))
    avg_return = _num(data.get("avg_adjusted_return"))
    win_rate = _num(data.get("win_rate"))
    drawdown = _num(data.get("max_drawdown"))
    if drawdown is None:
        drawdown = 0.0

    reasons: list[str] = []
    if n is None or avg_return is None or win_rate is None or not (0.0 <= win_rate <= 1.0):
        status = "probation"
        reasons.append("missing_or_invalid_metrics → fail-safe 落 probation（不推断、不退役）")
        action = "hold"
    elif n < th.min_samples:
        status = "probation"
        reasons.append(f"样本不足 n={n} < {th.min_samples} → probation（低样本不判死）")
        action = "hold"
    else:
        hard_retire = (avg_return <= 0 and win_rate < th.retire_max_win_rate) or (
            drawdown > th.retire_max_drawdown
        )
        weak = (
            avg_return <= 0 or win_rate < th.watch_min_win_rate or drawdown > th.active_max_drawdown
        )
        strong_active = (
            avg_return > 0
            and win_rate >= th.active_min_win_rate
            and drawdown <= th.active_max_drawdown
        )
        upgrade_ok = avg_return > th.upgrade_min_return and win_rate >= th.upgrade_min_win_rate
        if hard_retire:
            status = "retire"
            reasons.append(
                f"建议退役：avg_return={avg_return} win_rate={win_rate} drawdown={drawdown}"
                f"（阈值 retire: avg≤0&win<{th.retire_max_win_rate} 或 drawdown>{th.retire_max_drawdown}）"
            )
            action = "suggest_retire"
        elif prev == "watch" and strong_active and not upgrade_ok:
            status = "watch"
            reasons.append(
                f"watch 迟滞：未达升级门槛（需 avg>{th.upgrade_min_return} 且 win_rate≥{th.upgrade_min_win_rate}）"
            )
            action = "hold"
        elif weak:
            status = "watch"
            reasons.append(
                f"未达 active 门槛（avg={avg_return} win_rate={win_rate} drawdown={drawdown}）→ watch"
            )
            action = "downgrade" if prev == "active" else "hold"
        elif strong_active:
            status = "active"
            reasons.append(
                f"满足 active 门槛（avg={avg_return} win_rate={win_rate} drawdown={drawdown}）"
            )
            action = "promote" if prev in ("watch", "probation") else "keep"
        else:
            status = "watch"
            reasons.append("处于门槛边界 → watch（保守）")
            action = "downgrade" if prev == "active" else "hold"

    return {
        "strategy_name": strategy_name,
        "prev_status": prev,
        "status": status,
        "changed": prev != status,
        "action": action,
        "reasons": reasons,
        "metrics_used": {
            "n": n,
            "avg_adjusted_return": avg_return,
            "win_rate": win_rate,
            "max_drawdown": drawdown,
        },
        "thresholds": asdict(th),
        "read_only": True,
        "auto_delist": False,
        "note": _NOTE,
    }


def build_lifecycle_report(strategies: list[dict[str, Any]] | None) -> dict[str, Any]:
    """批量评估并汇总生命周期报告。每项输入：{name?, metrics, prev_status?}。"""
    decisions: list[dict[str, Any]] = []
    counts = dict.fromkeys(STATUSES, 0)
    transitions: list[dict[str, Any]] = []
    for item in strategies or []:
        if not isinstance(item, dict):
            continue
        decision = evaluate_strategy_lifecycle(
            item.get("metrics"),
            prev_status=item.get("prev_status"),
            strategy_name=item.get("name"),
            thresholds=item.get("thresholds"),
        )
        decisions.append(decision)
        counts[decision["status"]] = counts.get(decision["status"], 0) + 1
        if decision["changed"]:
            transitions.append(
                {
                    "strategy_name": decision["strategy_name"],
                    "from": decision["prev_status"],
                    "to": decision["status"],
                    "action": decision["action"],
                }
            )
    return {
        "generated_at": datetime.now().isoformat(),
        "total": len(decisions),
        "status_counts": counts,
        "transitions": transitions,
        "decisions": decisions,
        "read_only": True,
        "auto_delist": False,
        "note": _NOTE,
    }
