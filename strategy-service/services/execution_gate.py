"""四级执行闸门（3-2，2026-12-19）—— **只做影子/纸面，不触发真实订单**。

默认 `mode="shadow_only"`；6 项 readiness 分布在四级闸门，**缺一即挡**（缺字段/None/类型不符一律 fail-closed）：

| 级别 | 闸门 | readiness 项 | 通过条件 |
|---|---|---|---|
| L1 | 数据闸门 | `data_freshness` | freshness == "fresh" 且 0 ≤ data_age_seconds ≤ max_data_age_seconds |
| L1 | 数据闸门 | `no_lookahead` | lookahead_ok is True 且 signal_asof ≤ evaluated_at（缺一挡） |
| L2 | 期望闸门 | `positive_expectancy` | sample_size ≥ min_sample_size 且 expectancy > 0（来自 3-1b 胜率对账） |
| L3 | 风控/执行闸门 | `execution_card_t1` | execution_card 存在且 t1_enforced is True |
| L3 | 风控/执行闸门 | `stop_loss_position_limit` | 0 < stop_loss_pct ≤ max_stop_loss_pct（对齐既有 −8% 止损）、0 ≤ position_pct ≤ max_position_pct、0 ≤ total_exposure_pct ≤ max_total_exposure_pct |
| L4 | 人工闸门 | `human_confirmation` | human_confirmed is True |

4 类降级触发（任一命中 → `blocked` 且 `effective_mode="shadow_only"`）：
- `data_stale`：数据新鲜度/无未来任一项失败（含未来时间戳/未来函数）；
- `edge_erosion`：期望不为正或样本不足；
- `risk_breach`：止损/仓位/敞口任一项超限，或 drawdown_pct 超过 max_drawdown_pct（或为负/非法值）；
- `execution_failure`：执行卡缺失/未强制 T+1，或 A1 回执 `execution_receipt_ok` 非 True。

**硬约束**：本模块不导入任何下单/执行客户端（不触达 execution-service 或券商），
返回的 `trading_allowed` 恒为 False；`shadow_record` 只用于影子运行记录；
`live` 模式不在允许集合内——`ExecutionGateConfig(mode="live")` 抛 ValueError，
`load_gate_config_from_env()` 对未知/非法 mode 回退 `shadow_only`（fail-safe）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

ALLOWED_MODES: tuple[str, ...] = ("shadow_only", "paper")
DEFAULT_MODE = "shadow_only"
DEGRADATION_TRIGGERS: tuple[str, ...] = (
    "data_stale",
    "edge_erosion",
    "risk_breach",
    "execution_failure",
)
LEVELS: tuple[tuple[int, str], ...] = (
    (1, "data"),
    (2, "expectancy"),
    (3, "risk_execution"),
    (4, "human"),
)


@dataclass(frozen=True)
class ExecutionGateConfig:
    """闸门配置默认值（阈值与 shared/risk_config.py 既有风控口径对齐）。"""

    mode: str = DEFAULT_MODE
    max_data_age_seconds: float = 900.0
    min_sample_size: int = 30
    max_stop_loss_pct: float = 0.08  # 对齐既有 −8% 止损
    max_position_pct: float = 0.30  # 对齐 RiskConfig.max_position_ratio
    max_total_exposure_pct: float = 0.80
    max_drawdown_pct: float = 0.15

    def __post_init__(self) -> None:
        if self.mode not in ALLOWED_MODES:
            raise ValueError(
                f"mode 仅允许 {ALLOWED_MODES}（本模块只做影子/纸面，禁止 live），收到 {self.mode!r}"
            )


DEFAULT_GATE_CONFIG = ExecutionGateConfig()


def load_gate_config_from_env() -> ExecutionGateConfig:
    """从环境变量读取 mode（`QTS_EXECUTION_GATE_MODE`，默认 shadow_only）；非法值回退 shadow_only。"""
    mode = (os.environ.get("QTS_EXECUTION_GATE_MODE") or DEFAULT_MODE).strip().lower()
    if mode not in ALLOWED_MODES:
        mode = DEFAULT_MODE
    return ExecutionGateConfig(mode=mode)


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def decide_execution_gate(
    inputs: dict[str, Any] | None, config: ExecutionGateConfig | None = None
) -> dict[str, Any]:
    """评估四级执行闸门：返回决策、6 项 readiness、4 级结果、降级触发与影子记录。"""
    cfg = config or DEFAULT_GATE_CONFIG
    data = inputs if isinstance(inputs, dict) else {}
    evaluated_at = _coerce_dt(data.get("evaluated_at")) or datetime.now()
    items: list[dict[str, Any]] = []

    def add(name: str, level: int, passed: bool, reason: str) -> None:
        items.append({"name": name, "level": level, "passed": bool(passed), "reason": reason})

    # ---- L1 数据闸门 ----
    freshness = data.get("freshness")
    age = _as_float(data.get("data_age_seconds"))
    if freshness is None or age is None:
        add("data_freshness", 1, False, "missing_input")
    elif freshness != "fresh":
        add("data_freshness", 1, False, f"freshness={freshness}")
    elif age < 0 or age > cfg.max_data_age_seconds:
        add(
            "data_freshness",
            1,
            False,
            f"age_seconds={age} out_of_range(0,{cfg.max_data_age_seconds}]",
        )
    else:
        add("data_freshness", 1, True, "ok")

    lookahead_ok = data.get("lookahead_ok")
    signal_asof = _coerce_dt(data.get("signal_asof"))
    if not isinstance(lookahead_ok, bool) or signal_asof is None:
        add("no_lookahead", 1, False, "missing_input")
    elif lookahead_ok is not True:
        add("no_lookahead", 1, False, "lookahead_check_failed")
    elif signal_asof > evaluated_at:
        add("no_lookahead", 1, False, "signal_asof_in_future")
    else:
        add("no_lookahead", 1, True, "ok")

    # ---- L2 期望闸门 ----
    expectancy = _as_float(data.get("expectancy"))
    sample_raw = data.get("sample_size")
    sample_size: int | None = None
    if isinstance(sample_raw, int) and not isinstance(sample_raw, bool) and sample_raw >= 0:
        sample_size = sample_raw
    if expectancy is None or sample_size is None:
        add("positive_expectancy", 2, False, "missing_input")
    elif sample_size < cfg.min_sample_size:
        add(
            "positive_expectancy",
            2,
            False,
            f"insufficient_sample n={sample_size} < {cfg.min_sample_size}",
        )
    elif expectancy <= 0:
        add("positive_expectancy", 2, False, f"expectancy={expectancy} <= 0")
    else:
        add("positive_expectancy", 2, True, "ok")

    # ---- L3 风控/执行闸门 ----
    card = data.get("execution_card")
    if not isinstance(card, dict) or not card:
        add("execution_card_t1", 3, False, "missing_input")
    elif card.get("t1_enforced") is not True:
        add("execution_card_t1", 3, False, "t1_not_enforced")
    else:
        add("execution_card_t1", 3, True, "ok")

    stop_loss = _as_float(data.get("stop_loss_pct"))
    position = _as_float(data.get("position_pct"))
    exposure = _as_float(data.get("total_exposure_pct"))
    missing_risk = [
        name
        for name, value in (
            ("stop_loss_pct", stop_loss),
            ("position_pct", position),
            ("total_exposure_pct", exposure),
        )
        if value is None
    ]
    if missing_risk:
        add("stop_loss_position_limit", 3, False, "missing_input:" + ",".join(missing_risk))
    elif stop_loss is None or stop_loss <= 0 or stop_loss > cfg.max_stop_loss_pct + 1e-12:
        add(
            "stop_loss_position_limit",
            3,
            False,
            f"stop_loss_pct={stop_loss} out_of_range(0,{cfg.max_stop_loss_pct}]",
        )
    elif position is None or position < 0 or position > cfg.max_position_pct + 1e-12:
        add(
            "stop_loss_position_limit",
            3,
            False,
            f"position_pct={position} out_of_range[0,{cfg.max_position_pct}]",
        )
    elif exposure is None or exposure < 0 or exposure > cfg.max_total_exposure_pct + 1e-12:
        add(
            "stop_loss_position_limit",
            3,
            False,
            f"total_exposure_pct={exposure} out_of_range[0,{cfg.max_total_exposure_pct}]",
        )
    else:
        add("stop_loss_position_limit", 3, True, "ok")

    # ---- L4 人工闸门 ----
    human_confirmed = data.get("human_confirmed")
    if not isinstance(human_confirmed, bool):
        add("human_confirmation", 4, False, "missing_input")
    elif human_confirmed is not True:
        add("human_confirmation", 4, False, "human_not_confirmed")
    else:
        add("human_confirmation", 4, True, "ok")

    by_name = {item["name"]: item for item in items}

    # ---- 4 类降级触发 ----
    triggers: list[str] = []
    if not by_name["data_freshness"]["passed"] or not by_name["no_lookahead"]["passed"]:
        triggers.append("data_stale")
    if not by_name["positive_expectancy"]["passed"]:
        triggers.append("edge_erosion")
    drawdown = _as_float(data.get("drawdown_pct"))
    drawdown_breach = drawdown is not None and (drawdown < 0 or drawdown > cfg.max_drawdown_pct)
    if not by_name["stop_loss_position_limit"]["passed"] or drawdown_breach:
        triggers.append("risk_breach")
    receipt_ok = data.get("execution_receipt_ok")
    if not by_name["execution_card_t1"]["passed"] or (
        receipt_ok is not None and receipt_ok is not True
    ):
        triggers.append("execution_failure")

    levels_out: list[dict[str, Any]] = []
    all_passed = True
    for level_no, level_name in LEVELS:
        level_items = [item for item in items if item["level"] == level_no]
        passed = bool(level_items) and all(item["passed"] for item in level_items)
        if not passed:
            all_passed = False
        levels_out.append(
            {
                "level": level_no,
                "name": level_name,
                "passed": passed,
                "failed_items": [i["name"] for i in level_items if not i["passed"]],
            }
        )

    blocked = (not all_passed) or bool(triggers)
    if blocked:
        decision, effective_mode = "blocked", "shadow_only"
    elif cfg.mode == "paper":
        decision, effective_mode = "paper", "paper"
    else:
        decision, effective_mode = "shadow_only", "shadow_only"

    shadow_record = None
    if decision != "blocked":
        shadow_record = {
            "ts_code": data.get("ts_code"),
            "direction": data.get("direction"),
            "mode": effective_mode,
            "paper_only": True,
            "real_order_sent": False,
            "recorded_at": evaluated_at.isoformat(),
        }

    return {
        "decision": decision,
        "mode": cfg.mode,
        "effective_mode": effective_mode,
        "trading_allowed": False,
        "readiness_passed": all_passed,
        "readiness_passed_count": sum(1 for item in items if item["passed"]),
        "readiness_total": len(items),
        "degraded": bool(triggers),
        "degradation_triggers": triggers,
        "levels": levels_out,
        "items": items,
        "missing_inputs": [
            item["name"] for item in items if str(item["reason"]).startswith("missing_input")
        ],
        "shadow_record": shadow_record,
        "evaluated_at": evaluated_at.isoformat(),
        "config": asdict(cfg),
    }


def build_shadow_run_report(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总一组闸门决策为影子运行报告（只读统计，不代表策略收益）。"""
    total = len(decisions)
    decision_counts: dict[str, int] = {"shadow_only": 0, "paper": 0, "blocked": 0}
    trigger_counts: dict[str, int] = dict.fromkeys(DEGRADATION_TRIGGERS, 0)
    item_seen: dict[str, int] = {}
    item_failed: dict[str, int] = {}
    for decision in decisions:
        key = str(decision.get("decision", "blocked"))
        decision_counts[key] = decision_counts.get(key, 0) + 1
        for trigger in decision.get("degradation_triggers", []) or []:
            trigger_counts[str(trigger)] = trigger_counts.get(str(trigger), 0) + 1
        for item in decision.get("items", []) or []:
            name = str(item.get("name"))
            item_seen[name] = item_seen.get(name, 0) + 1
            if not item.get("passed"):
                item_failed[name] = item_failed.get(name, 0) + 1
    failure_rates = {
        name: {
            "failed": item_failed.get(name, 0),
            "evaluated": seen,
            "fail_rate": round(item_failed.get(name, 0) / seen, 4) if seen else 0.0,
        }
        for name, seen in sorted(item_seen.items())
    }
    blocked = decision_counts.get("blocked", 0)
    return {
        "generated_at": datetime.now().isoformat(),
        "total_decisions": total,
        "decision_counts": decision_counts,
        "blocked_rate": round(blocked / total, 4) if total else 0.0,
        "degradation_trigger_counts": trigger_counts,
        "readiness_failure_rates": failure_rates,
        "trading_allowed_count": sum(1 for d in decisions if d.get("trading_allowed")),
        "note": (
            "影子运行报告：trading_allowed 恒为 0（本闸门只做影子/纸面）；"
            "blocked_rate 仅反映输入是否满足闸门，不代表策略收益"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QTS 四级执行闸门影子评估（默认 shadow_only）")
    parser.add_argument(
        "--inputs", required=True, help="输入 JSON 文件：list[dict] 或 {'signals':[...]}"
    )
    parser.add_argument("--output", default="", help="影子报告输出路径（缺省打印到 stdout）")
    parser.add_argument("--mode", default=None, help="shadow_only（默认）/ paper")
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.inputs).read_text(encoding="utf-8"))
    if isinstance(payload, list):
        scenarios = payload
    elif isinstance(payload, dict):
        scenarios = payload.get("signals") or payload.get("inputs") or []
    else:
        scenarios = []
    cfg = ExecutionGateConfig(mode=args.mode) if args.mode else load_gate_config_from_env()
    decisions = [decide_execution_gate(scenario, cfg) for scenario in scenarios]
    report = build_shadow_run_report(decisions)
    report["decisions"] = decisions
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
