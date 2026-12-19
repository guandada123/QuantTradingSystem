"""4-2：情绪周期（六阶段 + 亏钱效应闸门 + regime_mult 影子值 + 回测对照）测试。"""

from __future__ import annotations

import pytest
from services.market_sentiment import (
    LOSS_EFFECT_GATE_CAP,
    PHASE_MAPPING,
    backtest_compare_regime_mult,
    classify_sentiment,
)


def _scenario(**overrides):
    base = {
        "advance_count": 2500,
        "decline_count": 2500,
        "limit_up_count": 40,
        "limit_down_count": 5,
        "broken_board_count": 5,
        "index_return_pct": 0.0,
        "prev_phase": None,
    }
    base.update(overrides)
    return base


def test_phase_mapping_table_is_complete_and_explainable():
    assert set(PHASE_MAPPING) == {"freeze", "start", "main_rally", "climax", "ebb", "repair"}
    caps = {phase: meta["position_cap"] for phase, meta in PHASE_MAPPING.items()}
    assert caps == {
        "freeze": 0.20,
        "start": 0.60,
        "main_rally": 1.00,
        "climax": 0.50,
        "ebb": 0.20,
        "repair": 0.50,
    }
    labels = {phase: meta["label_cn"] for phase, meta in PHASE_MAPPING.items()}
    assert labels == {
        "freeze": "冰点",
        "start": "启动",
        "main_rally": "主升",
        "climax": "高潮",
        "ebb": "退潮",
        "repair": "修复",
    }


@pytest.mark.parametrize(
    ("name", "inputs", "expected_phase", "expected_mult", "expected_gate"),
    [
        (
            "freeze",
            _scenario(
                advance_count=800,
                decline_count=4200,
                limit_up_count=10,
                limit_down_count=35,
                broken_board_count=5,
                index_return_pct=-2.0,
            ),
            "freeze",
            0.20,
            True,
        ),
        (
            "start",
            _scenario(
                advance_count=2700,
                decline_count=2200,
                limit_up_count=45,
                limit_down_count=8,
                broken_board_count=8,
                index_return_pct=1.0,
                prev_phase="repair",
            ),
            "start",
            0.60,
            False,
        ),
        (
            "main_rally",
            _scenario(
                advance_count=3300,
                decline_count=1800,
                limit_up_count=70,
                limit_down_count=5,
                broken_board_count=10,
                index_return_pct=1.5,
                prev_phase="start",
            ),
            "main_rally",
            1.00,
            False,
        ),
        (
            "climax",
            _scenario(
                advance_count=3000,
                decline_count=2000,
                limit_up_count=95,
                limit_down_count=6,
                broken_board_count=30,
                index_return_pct=2.0,
                prev_phase="main_rally",
            ),
            "climax",
            0.50,
            False,
        ),
        (
            "ebb",
            _scenario(
                advance_count=1900,
                decline_count=3100,
                limit_up_count=30,
                limit_down_count=22,
                broken_board_count=15,
                index_return_pct=-1.2,
                prev_phase="climax",
            ),
            "ebb",
            0.20,
            False,
        ),
        (
            "repair",
            _scenario(
                advance_count=2400,
                decline_count=2600,
                limit_up_count=25,
                limit_down_count=6,
                broken_board_count=8,
                index_return_pct=0.3,
                prev_phase="ebb",
            ),
            "repair",
            0.50,
            False,
        ),
    ],
)
def test_six_canonical_phases(name, inputs, expected_phase, expected_mult, expected_gate):
    result = classify_sentiment(inputs)
    assert result["phase"] == expected_phase, (name, result)
    assert result["regime_mult"] == expected_mult
    assert result["loss_effect_gate"] is expected_gate
    assert result["label_cn"] == PHASE_MAPPING[expected_phase]["label_cn"]
    assert result["reasons"]
    assert "不接实盘自动下单" in result["mapping_note"]
    assert result["metrics"]["breadth"] >= 0.0


def test_loss_effect_gate_caps_regime_mult_even_in_climax():
    inputs = _scenario(
        advance_count=3000,
        decline_count=2000,
        limit_up_count=90,
        limit_down_count=31,  # 跌停潮 → gate
        broken_board_count=60,  # 炸板率 0.4
        prev_phase="main_rally",
        index_return_pct=1.0,
    )
    result = classify_sentiment(inputs)
    assert result["loss_effect_gate"] is True
    assert any("跌停潮" in reason for reason in result["gate_reasons"])
    assert result["regime_mult"] == LOSS_EFFECT_GATE_CAP
    assert result["phase"] in ("climax", "ebb")


@pytest.mark.parametrize(
    "bad_inputs",
    [
        {},
        None,
        _scenario(advance_count=0, decline_count=0),
        _scenario(advance_count=-1),
        _scenario(limit_up_count=None),
        _scenario(limit_down_count="abc"),
        _scenario(broken_board_count=-2),
    ],
)
def test_missing_or_invalid_inputs_fail_closed(bad_inputs):
    result = classify_sentiment(bad_inputs)
    assert result["phase"] == "freeze"
    assert result["regime_mult"] == 0.0
    assert result["loss_effect_gate"] is True
    assert "missing_input" in result["reasons"][0]
    assert result["gate_reasons"] == ["missing_input"]


def test_unknown_prev_phase_is_ignored():
    inputs = _scenario(prev_phase="not-a-phase")
    result = classify_sentiment(inputs)
    assert result["prev_phase"] is None
    assert result["phase"] in PHASE_MAPPING


def test_backtest_compare_regime_mult_weighted_vs_baseline():
    observations = [
        {"phase": "start", "forward_return": 0.02},
        {"phase": "main_rally", "forward_return": 0.03},
        {"phase": "ebb", "forward_return": -0.01},
        {"phase": "freeze", "forward_return": -0.02},
        {"phase": "climax", "forward_return": 0.01},
    ]
    report = backtest_compare_regime_mult(observations)
    assert report["n"] == 5
    assert report["baseline_avg_return"] == pytest.approx(0.006, abs=1e-9)
    # 0.6*0.02 + 1.0*0.03 + 0.2*(-0.01) + 0.2*(-0.02) + 0.5*0.01 = 0.041 → /5 = 0.0082
    assert report["weighted_avg_return"] == pytest.approx(0.0082, abs=1e-9)
    assert report["delta"] == pytest.approx(0.0022, abs=1e-9)
    assert report["verdict"] == "mapping_helped_in_sample"
    assert report["phases"]["main_rally"]["n"] == 1
    assert report["phases"]["main_rally"]["position_cap"] == 1.0
    assert report["phases"]["ebb"]["win_rate"] == 0.0
    assert "不是盈利承诺" in report["note"]


def test_backtest_compare_handles_hurt_and_empty_and_clamps_mult():
    hurt = backtest_compare_regime_mult(
        [
            {"phase": "ebb", "forward_return": 0.05},
            {"phase": "freeze", "forward_return": 0.05},
        ]
    )
    assert hurt["baseline_avg_return"] == pytest.approx(0.05)
    assert hurt["weighted_avg_return"] == pytest.approx(0.01)
    assert hurt["verdict"] == "mapping_hurt_in_sample"

    empty = backtest_compare_regime_mult([])
    assert empty["n"] == 0
    assert empty["verdict"] == "no_observations"
    assert empty["baseline_avg_return"] is None

    clamped = backtest_compare_regime_mult(
        [
            {"phase": "start", "forward_return": 0.01, "regime_mult": 5.0},
            {"phase": "start", "forward_return": 0.01},
            {"phase": "bogus", "forward_return": 0.99},
        ]
    )
    assert clamped["n"] == 2
    assert clamped["weighted_avg_return"] == pytest.approx(0.008, abs=1e-9)  # (1.0+0.6)/2*0.01
