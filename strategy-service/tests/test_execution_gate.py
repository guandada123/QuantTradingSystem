"""3-2：四级执行闸门（shadow_only 默认，缺一即挡，不触发真实订单）回归测试。"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from services.execution_gate import (
    ALLOWED_MODES,
    DEFAULT_MODE,
    DEGRADATION_TRIGGERS,
    ExecutionGateConfig,
    build_shadow_run_report,
    decide_execution_gate,
    load_gate_config_from_env,
    main,
)

MODULE_PATH = Path(__file__).resolve().parents[1] / "services" / "execution_gate.py"


def _valid_inputs(**overrides):
    base = {
        "ts_code": "000001.SZ",
        "direction": "BUY",
        "freshness": "fresh",
        "data_age_seconds": 30,
        "lookahead_ok": True,
        "signal_asof": "2026-12-18T10:00:00",
        "evaluated_at": "2026-12-18T10:01:00",
        "expectancy": 0.012,
        "sample_size": 120,
        "execution_card": {"card_id": "card-1", "t1_enforced": True},
        "stop_loss_pct": 0.08,
        "position_pct": 0.15,
        "total_exposure_pct": 0.45,
        "human_confirmed": True,
    }
    base.update(overrides)
    return base


KEY_TO_ITEM = {
    "freshness": "data_freshness",
    "data_age_seconds": "data_freshness",
    "lookahead_ok": "no_lookahead",
    "signal_asof": "no_lookahead",
    "expectancy": "positive_expectancy",
    "sample_size": "positive_expectancy",
    "execution_card": "execution_card_t1",
    "stop_loss_pct": "stop_loss_position_limit",
    "position_pct": "stop_loss_position_limit",
    "total_exposure_pct": "stop_loss_position_limit",
    "human_confirmed": "human_confirmation",
}


def test_all_six_pass_default_mode_is_shadow_only():
    decision = decide_execution_gate(_valid_inputs())
    assert decision["decision"] == "shadow_only"
    assert decision["mode"] == "shadow_only" == DEFAULT_MODE
    assert decision["effective_mode"] == "shadow_only"
    assert decision["trading_allowed"] is False
    assert decision["readiness_passed"] is True
    assert decision["readiness_passed_count"] == 6
    assert decision["readiness_total"] == 6
    assert decision["degradation_triggers"] == []
    assert decision["degraded"] is False
    assert decision["missing_inputs"] == []
    assert len(decision["levels"]) == 4
    assert all(level["passed"] for level in decision["levels"])
    record = decision["shadow_record"]
    assert record["paper_only"] is True
    assert record["real_order_sent"] is False
    assert record["mode"] == "shadow_only"
    assert record["ts_code"] == "000001.SZ"


@pytest.mark.parametrize(
    ("key", "item_name"),
    list(KEY_TO_ITEM.items()),
)
def test_missing_any_input_blocks_fail_closed(key, item_name):
    inputs = _valid_inputs()
    inputs.pop(key)
    decision = decide_execution_gate(inputs)
    assert decision["decision"] == "blocked"
    assert decision["effective_mode"] == "shadow_only"
    assert decision["trading_allowed"] is False
    assert decision["readiness_passed"] is False
    assert decision["shadow_record"] is None
    assert item_name in decision["missing_inputs"]
    failed = [i for i in decision["items"] if i["name"] == item_name and not i["passed"]]
    assert failed and str(failed[0]["reason"]).startswith("missing_input")


def test_l1_data_failures_trigger_data_stale():
    for overrides in (
        {"freshness": "stale"},
        {"data_age_seconds": 901},
        {"data_age_seconds": -1},
        {"lookahead_ok": False},
        {"signal_asof": "2026-12-18T10:05:00"},  # 晚于 evaluated_at（未来）
    ):
        decision = decide_execution_gate(_valid_inputs(**overrides))
        assert decision["decision"] == "blocked"
        assert "data_stale" in decision["degradation_triggers"]
        assert decision["levels"][0]["passed"] is False
        assert decision["trading_allowed"] is False


def test_l2_expectancy_failures_trigger_edge_erosion():
    for overrides in (
        {"expectancy": 0},
        {"expectancy": -0.01},
        {"sample_size": 29},
    ):
        decision = decide_execution_gate(_valid_inputs(**overrides))
        assert decision["decision"] == "blocked"
        assert decision["degradation_triggers"] == ["edge_erosion"]
        assert decision["levels"][1]["passed"] is False
        assert decision["trading_allowed"] is False


def test_l3_risk_and_execution_failures_trigger_respective_categories():
    risk_cases = (
        {"stop_loss_pct": 0.09},
        {"stop_loss_pct": 0.0},
        {"position_pct": 0.31},
        {"total_exposure_pct": 0.81},
    )
    for overrides in risk_cases:
        decision = decide_execution_gate(_valid_inputs(**overrides))
        assert decision["decision"] == "blocked", overrides
        assert "risk_breach" in decision["degradation_triggers"], overrides
        assert decision["levels"][2]["passed"] is False

    for card in ({}, {"card_id": "x", "t1_enforced": False}, {"card_id": "x"}):
        decision = decide_execution_gate(_valid_inputs(execution_card=card))
        assert decision["decision"] == "blocked"
        assert "execution_failure" in decision["degradation_triggers"]
        assert decision["levels"][2]["passed"] is False


def test_drawdown_and_receipt_degradation_triggers():
    drawdown = decide_execution_gate(_valid_inputs(drawdown_pct=0.2))
    assert drawdown["decision"] == "blocked"
    assert drawdown["degradation_triggers"] == ["risk_breach"]
    assert drawdown["readiness_passed"] is True  # 6 项通过但降级触发仍挡

    negative_dd = decide_execution_gate(_valid_inputs(drawdown_pct=-0.01))
    assert negative_dd["decision"] == "blocked"
    assert "risk_breach" in negative_dd["degradation_triggers"]

    receipt_bad = decide_execution_gate(_valid_inputs(execution_receipt_ok=False))
    assert receipt_bad["decision"] == "blocked"
    assert receipt_bad["degradation_triggers"] == ["execution_failure"]

    receipt_ok = decide_execution_gate(_valid_inputs(execution_receipt_ok=True, drawdown_pct=0.1))
    assert receipt_ok["decision"] == "shadow_only"
    assert receipt_ok["degradation_triggers"] == []


def test_human_confirmation_failure_blocks_without_degradation_trigger():
    decision = decide_execution_gate(_valid_inputs(human_confirmed=False))
    assert decision["decision"] == "blocked"
    assert decision["levels"][3]["passed"] is False
    assert decision["degradation_triggers"] == []
    assert decision["shadow_record"] is None


def test_paper_mode_and_downgrade_to_shadow_only():
    paper = ExecutionGateConfig(mode="paper")
    ok = decide_execution_gate(_valid_inputs(), paper)
    assert ok["decision"] == "paper"
    assert ok["effective_mode"] == "paper"
    assert ok["trading_allowed"] is False
    assert ok["shadow_record"]["paper_only"] is True
    assert ok["shadow_record"]["real_order_sent"] is False

    degraded = decide_execution_gate(_valid_inputs(expectancy=-0.05), paper)
    assert degraded["decision"] == "blocked"
    assert degraded["effective_mode"] == "shadow_only"
    assert "edge_erosion" in degraded["degradation_triggers"]


def test_config_rejects_live_and_env_falls_back_safely(monkeypatch):
    assert ALLOWED_MODES == ("shadow_only", "paper")
    with pytest.raises(ValueError):
        ExecutionGateConfig(mode="live")

    monkeypatch.delenv("QTS_EXECUTION_GATE_MODE", raising=False)
    assert load_gate_config_from_env().mode == "shadow_only"

    monkeypatch.setenv("QTS_EXECUTION_GATE_MODE", "live")
    assert load_gate_config_from_env().mode == "shadow_only"

    monkeypatch.setenv("QTS_EXECUTION_GATE_MODE", "garbage")
    assert load_gate_config_from_env().mode == "shadow_only"

    monkeypatch.setenv("QTS_EXECUTION_GATE_MODE", "paper")
    assert load_gate_config_from_env().mode == "paper"


@pytest.mark.parametrize("bad", [None, "oops", [], 123])
def test_malformed_inputs_block_all_six(bad):
    decision = decide_execution_gate(bad)  # type: ignore[arg-type]
    assert decision["decision"] == "blocked"
    assert decision["readiness_passed"] is False
    assert decision["readiness_passed_count"] == 0
    assert decision["readiness_total"] == 6
    assert len(decision["missing_inputs"]) == 6
    assert decision["trading_allowed"] is False


def test_shadow_run_report_aggregation(tmp_path, monkeypatch):
    scenarios = [
        _valid_inputs(),
        _valid_inputs(freshness="stale"),
        _valid_inputs(expectancy=-0.02),
        _valid_inputs(freshness="stale", execution_card={}),
    ]
    decisions = [decide_execution_gate(s) for s in scenarios]
    paper_decision = decide_execution_gate(_valid_inputs(), ExecutionGateConfig(mode="paper"))
    report = build_shadow_run_report(decisions + [paper_decision])
    assert report["total_decisions"] == 5
    assert report["decision_counts"] == {"shadow_only": 1, "paper": 1, "blocked": 3}
    assert report["blocked_rate"] == 0.6
    assert report["trading_allowed_count"] == 0
    assert report["degradation_trigger_counts"]["data_stale"] == 2
    assert report["degradation_trigger_counts"]["edge_erosion"] == 1
    assert report["degradation_trigger_counts"]["execution_failure"] == 1
    assert report["degradation_trigger_counts"]["risk_breach"] == 0
    assert set(report["readiness_failure_rates"]) == {
        "data_freshness",
        "no_lookahead",
        "positive_expectancy",
        "execution_card_t1",
        "stop_loss_position_limit",
        "human_confirmation",
    }
    assert report["readiness_failure_rates"]["data_freshness"] == {
        "failed": 2,
        "evaluated": 5,
        "fail_rate": 0.4,
    }
    assert "影子运行报告" in report["note"]
    assert set(DEGRADATION_TRIGGERS) == {
        "data_stale",
        "edge_erosion",
        "risk_breach",
        "execution_failure",
    }

    inputs_file = tmp_path / "inputs.json"
    inputs_file.write_text(
        json.dumps([_valid_inputs(), _valid_inputs(freshness="stale")], ensure_ascii=False),
        encoding="utf-8",
    )
    out_file = tmp_path / "report.json"
    monkeypatch.delenv("QTS_EXECUTION_GATE_MODE", raising=False)
    assert main(["--inputs", str(inputs_file), "--output", str(out_file)]) == 0
    cli_report = json.loads(out_file.read_text(encoding="utf-8"))
    assert cli_report["total_decisions"] == 2
    assert cli_report["decision_counts"]["shadow_only"] == 1
    assert cli_report["decision_counts"]["blocked"] == 1
    assert cli_report["trading_allowed_count"] == 0
    assert len(cli_report["decisions"]) == 2


def test_module_does_not_import_order_execution_code():
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden_prefixes = (
        "services.execution_client",
        "services.trade_executor",
        "api.execution",
        "requests",
        "httpx",
        "urllib",
        "http",
    )
    assert not any(name.startswith(forbidden_prefixes) for name in imported), imported
    # 仅允许标准库级 import（不依赖任何服务内模块）
    assert all(not name.startswith("services.") for name in imported), imported
