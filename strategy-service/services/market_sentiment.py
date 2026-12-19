"""情绪周期（4-2，2026-12-19）：六阶段划分 + 亏钱效应闸门 → regime_mult（影子值）。

阶段与仓位上限映射（**初始未验证假设，需回测证伪；只输出影子值，不接实盘自动下单**）：

| 阶段 | phase | 仓位上限 position_cap |
|---|---|---:|
| 冰点 | `freeze` | 0.20 |
| 启动 | `start` | 0.60 |
| 主升 | `main_rally` | 1.00 |
| 高潮 | `climax` | 0.50 |
| 退潮 | `ebb` | 0.20 |
| 修复 | `repair` | 0.50 |

输入（市场宽度与涨跌停情绪）：
`advance_count` / `decline_count` / `limit_up_count` / `limit_down_count` /
`broken_board_count`（炸板数，可选默认 0）/ `index_return_pct`（可选）/ `prev_phase`（可选，用于状态迁移）。

派生：`breadth = advance/(advance+decline)`；`limit_net = limit_up - limit_down`；
`broken_rate = broken/(limit_up+broken)`。

**亏钱效应闸门**（任一命中 → `loss_effect_gate=True` 且 `regime_mult` 压到 `LOSS_EFFECT_GATE_CAP=0.2`）：
- `limit_down_count ≥ 10 且 breadth < 0.35`；
- `broken_rate ≥ 0.50 且 breadth < 0.45`（炸板过半且宽度弱）；
- `limit_down_count ≥ 30`（跌停潮）。

输入缺失/非法：fail-closed → `phase=freeze`、`regime_mult=0.0`、`reasons=["missing_input"]`。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

PHASE_MAPPING: dict[str, dict[str, Any]] = {
    "freeze": {"label_cn": "冰点", "position_cap": 0.20},
    "start": {"label_cn": "启动", "position_cap": 0.60},
    "main_rally": {"label_cn": "主升", "position_cap": 1.00},
    "climax": {"label_cn": "高潮", "position_cap": 0.50},
    "ebb": {"label_cn": "退潮", "position_cap": 0.20},
    "repair": {"label_cn": "修复", "position_cap": 0.50},
}
LOSS_EFFECT_GATE_CAP = 0.20
RULE_THRESHOLDS: dict[str, float] = {
    "breadth_strong": 0.55,
    "breadth_weak": 0.40,
    "limit_up_warm": 30,
    "limit_up_hot": 55,
    "limit_up_climax": 80,
    "limit_down_high": 15,
    "limit_down_freeze": 20,
    "broken_rate_high": 0.20,
    "broken_rate_ebb": 0.25,
    "loss_gate_limit_down": 10,
    "loss_gate_breadth": 0.35,
    "loss_gate_broken_rate": 0.50,
    "loss_gate_broken_breadth": 0.45,
    "loss_gate_limit_down_extreme": 30,
}
_MAPPING_NOTE = (
    "阶段→仓位上限映射为初始未验证假设，需按 A2/A3 回测口径独立证伪后才可讨论启用；"
    "本模块只输出 regime_mult 影子值，不接实盘自动下单"
)
_COMPARE_NOTE = "样本内对照，不是盈利承诺；阶段→仓位映射需独立回测（A2/A3 口径）证伪后才可讨论启用"


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _non_negative_int(value: Any) -> int | None:
    num = _num(value)
    if num is None or num < 0 or int(num) != num:
        return None
    return int(num)


def classify_sentiment(inputs: dict[str, Any] | None) -> dict[str, Any]:
    """按市场宽度与涨跌停情绪判定六阶段并给出 regime_mult 影子值。"""
    data = inputs if isinstance(inputs, dict) else {}
    previous = data.get("prev_phase")
    prev_phase = str(previous) if isinstance(previous, str) and previous in PHASE_MAPPING else None

    advance = _non_negative_int(data.get("advance_count"))
    decline = _non_negative_int(data.get("decline_count"))
    limit_up = _non_negative_int(data.get("limit_up_count"))
    limit_down = _non_negative_int(data.get("limit_down_count"))
    broken_raw = data.get("broken_board_count", 0)
    broken = _non_negative_int(broken_raw if broken_raw is not None else 0)
    index_ret = _num(data.get("index_return_pct"))

    missing = (
        advance is None
        or decline is None
        or limit_up is None
        or limit_down is None
        or broken is None
        or (advance + decline) == 0
    )
    if missing:
        return {
            "phase": "freeze",
            "label_cn": PHASE_MAPPING["freeze"]["label_cn"],
            "regime_mult": 0.0,
            "loss_effect_gate": True,
            "gate_reasons": ["missing_input"],
            "reasons": ["missing_input：宽度/涨跌停统计缺失或非法 → fail-closed 按冰点 0 仓位"],
            "metrics": {},
            "prev_phase": prev_phase,
            "mapping_note": _MAPPING_NOTE,
            "rules": dict(RULE_THRESHOLDS),
        }

    assert advance is not None and decline is not None  # noqa: S101 — 窄化类型
    assert limit_up is not None and limit_down is not None and broken is not None  # noqa: S101
    breadth = advance / (advance + decline)
    broken_rate = broken / (limit_up + broken) if (limit_up + broken) > 0 else 0.0
    limit_net = limit_up - limit_down
    th = RULE_THRESHOLDS

    gate_reasons: list[str] = []
    if limit_down >= th["loss_gate_limit_down"] and breadth < th["loss_gate_breadth"]:
        gate_reasons.append(
            f"跌停≥{int(th['loss_gate_limit_down'])} 且宽度<{th['loss_gate_breadth']}（亏钱效应）"
        )
    if broken_rate >= th["loss_gate_broken_rate"] and breadth < th["loss_gate_broken_breadth"]:
        gate_reasons.append(
            f"炸板率≥{th['loss_gate_broken_rate']:.0%} 且宽度<{th['loss_gate_broken_breadth']}"
        )
    if limit_down >= th["loss_gate_limit_down_extreme"]:
        gate_reasons.append(f"跌停≥{int(th['loss_gate_limit_down_extreme'])}（跌停潮）")
    loss_gate = bool(gate_reasons)

    phase: str
    reasons: list[str]
    if limit_net <= -10 or (limit_down >= th["limit_down_freeze"] and breadth < th["breadth_weak"]):
        if prev_phase in ("climax", "main_rally", "start", "ebb") and breadth >= 0.25:
            phase = "ebb"
            reasons = [f"前一阶段 {prev_phase} 且涨停净额为负/跌停多 → 退潮"]
        else:
            phase = "freeze"
            reasons = ["涨停净额为负或跌停≥20且宽度弱 → 冰点"]
    elif prev_phase == "climax" and (
        broken_rate >= th["broken_rate_high"] or limit_up < 50 or breadth < 0.5
    ):
        phase = "ebb"
        reasons = ["高潮后炸板率上升/涨停回落/宽度走弱 → 退潮"]
    elif prev_phase == "main_rally" and (
        limit_up < 50 or breadth < 0.5 or broken_rate >= th["broken_rate_ebb"]
    ):
        phase = "ebb"
        reasons = ["主升后动能衰减（涨停<50 或宽度<0.5 或炸板率≥25%）→ 退潮"]
    elif (
        limit_up >= th["limit_up_climax"]
        and broken_rate >= th["broken_rate_high"]
        and breadth >= 0.5
    ):
        phase = "climax"
        reasons = ["涨停≥80 + 炸板率≥20% + 宽度≥0.5 → 高潮"]
    elif prev_phase == "climax" and limit_up >= 60 and breadth >= th["breadth_strong"]:
        phase = "climax"
        reasons = ["高潮延续（涨停≥60 且宽度≥0.55）"]
    elif (
        prev_phase in ("start", "repair", "main_rally")
        and limit_up >= th["limit_up_hot"]
        and breadth >= th["breadth_strong"]
        and limit_down <= 10
    ):
        phase = "main_rally"
        reasons = ["启动后涨停扩散、宽度强、跌停≤10 → 主升"]
    elif prev_phase is None and limit_up >= 70 and breadth >= 0.60 and limit_down <= 10:
        phase = "main_rally"
        reasons = ["无前值但涨停≥70/宽度≥0.6/跌停≤10 → 主升"]
    elif limit_up >= th["limit_up_warm"] and breadth >= 0.45 and limit_up >= 2 * max(limit_down, 1):
        phase = "start"
        reasons = ["涨停回升（≥30 且≥2×跌停）/宽度≥0.45 → 启动"]
    elif (
        prev_phase in ("freeze", "ebb")
        and limit_down <= 10
        and breadth >= th["breadth_weak"]
        and limit_up >= 15
    ):
        phase = "repair"
        reasons = ["跌停回落至≤10、宽度回到≥0.4、涨停≥15 → 修复"]
    elif prev_phase in ("freeze", "ebb"):
        phase = "repair" if breadth >= th["breadth_weak"] else "freeze"
        reasons = [f"前值 {prev_phase} 且宽度{'>=' if phase == 'repair' else '<'}0.4 → {phase}"]
    elif limit_down >= th["loss_gate_limit_down"] and breadth < 0.45:
        phase = "ebb"
        reasons = ["跌停≥10 且宽度<0.45 → 退潮"]
    elif limit_up >= limit_down and breadth >= 0.45:
        phase = "repair"
        reasons = ["涨停≥跌停且宽度≥0.45 → 修复"]
    else:
        phase = "freeze"
        reasons = ["其他弱势组合 → 冰点"]

    regime_mult = float(PHASE_MAPPING[phase]["position_cap"])
    if loss_gate:
        regime_mult = min(regime_mult, LOSS_EFFECT_GATE_CAP)
    return {
        "phase": phase,
        "label_cn": PHASE_MAPPING[phase]["label_cn"],
        "regime_mult": regime_mult,
        "loss_effect_gate": loss_gate,
        "gate_reasons": gate_reasons,
        "reasons": reasons,
        "metrics": {
            "breadth": round(breadth, 4),
            "limit_net": limit_net,
            "broken_rate": round(broken_rate, 4),
            "index_return_pct": index_ret,
        },
        "prev_phase": prev_phase,
        "mapping_note": _MAPPING_NOTE,
        "rules": dict(RULE_THRESHOLDS),
    }


def backtest_compare_regime_mult(observations: list[dict[str, Any]] | None) -> dict[str, Any]:
    """回测对照：按阶段映射的 regime_mult 加权收益 vs 始终满仓(1.0)基准等权收益。

    observations: `[{"phase": "start", "forward_return": 0.02, "regime_mult": 0.6?}, ...]`
    （`regime_mult` 可省略，按 `PHASE_MAPPING[phase]["position_cap"]`；>1 或 <0 截断到 [0,1]）
    """
    rows = [
        item
        for item in (observations or [])
        if isinstance(item, dict)
        and item.get("phase") in PHASE_MAPPING
        and _num(item.get("forward_return")) is not None
    ]
    if not rows:
        return {
            "n": 0,
            "phases": {},
            "baseline_avg_return": None,
            "weighted_avg_return": None,
            "delta": None,
            "verdict": "no_observations",
            "note": _COMPARE_NOTE,
        }
    per_phase: dict[str, list[float]] = defaultdict(list)
    baseline_sum = 0.0
    weighted_sum = 0.0
    for item in rows:
        phase = str(item["phase"])
        ret = float(_num(item["forward_return"]) or 0.0)
        raw_mult = _num(item.get("regime_mult"))
        mult = raw_mult if raw_mult is not None else float(PHASE_MAPPING[phase]["position_cap"])
        mult = max(0.0, min(1.0, mult))
        per_phase[phase].append(ret)
        baseline_sum += ret
        weighted_sum += mult * ret
    n = len(rows)
    baseline_avg = baseline_sum / n
    weighted_avg = weighted_sum / n
    delta = weighted_avg - baseline_avg
    phases = {
        phase: {
            "n": len(returns),
            "avg_return": round(sum(returns) / len(returns), 6),
            "win_rate": round(sum(1 for r in returns if r > 0) / len(returns), 4),
            "position_cap": PHASE_MAPPING[phase]["position_cap"],
        }
        for phase, returns in sorted(per_phase.items())
    }
    if delta > 0:
        verdict = "mapping_helped_in_sample"
    elif delta < 0:
        verdict = "mapping_hurt_in_sample"
    else:
        verdict = "neutral_in_sample"
    return {
        "n": n,
        "phases": phases,
        "baseline_avg_return": round(baseline_avg, 6),
        "weighted_avg_return": round(weighted_avg, 6),
        "delta": round(delta, 6),
        "verdict": verdict,
        "note": _COMPARE_NOTE,
    }
