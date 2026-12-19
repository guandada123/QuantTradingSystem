"""4-3：Kelly + ATR 影子仓位测算测试（shared/position_sizing.py）。"""

from __future__ import annotations

import pytest

from shared.position_sizing import atr_kelly_position_size, kelly_fraction


def test_kelly_fraction_formula_and_bounds():
    # p=0.6, b=2 → raw = 0.6 - 0.4/2 = 0.4；半 Kelly = 0.2
    assert kelly_fraction(0.6, 2.0) == pytest.approx(0.2)
    # 负期望 → 0
    assert kelly_fraction(0.4, 1.0) == 0.0
    # 赔率非法 → 0
    assert kelly_fraction(0.6, 0.0) == 0.0
    assert kelly_fraction(0.6, None) == 0.0
    assert kelly_fraction(None, 2.0) == 0.0
    assert kelly_fraction(1.2, 2.0) == 0.0
    # 封顶 max_weight
    assert kelly_fraction(0.9, 5.0) == 0.25
    assert kelly_fraction(0.9, 5.0, max_weight=0.1) == 0.1
    assert kelly_fraction(0.6, 2.0, fraction=1.0) == pytest.approx(0.25)


def test_atr_stop_capped_by_existing_8pct_stop_loss():
    result = atr_kelly_position_size(price=100.0, atr=10.0, equity=1_000_000.0)
    assert result["shadow"] is True
    assert result["atr_stop_distance"] == 20.0
    assert result["stop_cap_distance"] == 8.0
    assert result["stop_distance"] == 8.0
    assert result["stop_price"] == 92.0
    assert result["risk_budget"] == 10000.0
    assert result["planned_risk"] == 9600.0  # 1200 股 × 8 元
    assert result["shares"] == 1200
    assert result["lots"] == 12
    assert result["weight"] == pytest.approx(0.12)
    assert result["capped_by"] == ["risk"]
    assert result["reason"] == "ok"
    assert "不自动实盘下单" in result["note"]


def test_atr_stop_used_when_tighter_than_8pct():
    result = atr_kelly_position_size(price=100.0, atr=2.0, equity=1_000_000.0)
    assert result["stop_distance"] == 4.0
    assert result["stop_price"] == 96.0
    assert result["shares"] == 2500
    assert result["lots"] == 25
    assert result["weight"] == pytest.approx(0.25)
    assert result["planned_risk"] == 10000.0


def test_lot_rounding_and_below_one_lot():
    result = atr_kelly_position_size(price=100.0, atr=10.0, equity=10_000.0)
    # 风险预算 100 / 8 = 12.5 股 → 不足 1 手
    assert result["shares"] == 0
    assert result["lots"] == 0
    assert result["planned_risk"] == 0.0
    assert result["reason"] == "below_one_lot"
    assert result["capped_by"] == ["risk"]


def test_kelly_cap_and_regime_mult_position_cap():
    kelly_limited = atr_kelly_position_size(
        price=100.0,
        atr=1.0,  # stop_distance = min(2, 8)=2 → 风险候选 5000 股
        equity=1_000_000.0,
        win_rate=0.65,
        payoff_ratio=3.0,
    )
    # kelly = (0.65 - 0.35/3) * 0.5 = 0.2667 → 封顶 0.25 → 2500 股；仓位上限 3000 股；风险候选 5000 股
    assert kelly_limited["kelly_weight"] == 0.25
    assert kelly_limited["shares"] == 2500
    assert kelly_limited["capped_by"] == ["kelly"]
    assert kelly_limited["weight"] <= kelly_limited["effective_position_cap"]

    regime_limited = atr_kelly_position_size(
        price=100.0,
        atr=1.0,
        equity=1_000_000.0,
        win_rate=0.65,
        payoff_ratio=3.0,
        regime_mult=0.5,
    )
    assert regime_limited["effective_position_cap"] == 0.15
    assert regime_limited["shares"] == 1500
    assert regime_limited["capped_by"] == ["position_cap"]
    assert regime_limited["weight"] == pytest.approx(0.15)

    zero_mult = atr_kelly_position_size(price=100.0, atr=1.0, equity=1_000_000.0, regime_mult=0.0)
    assert zero_mult["shares"] == 0
    assert zero_mult["reason"] == "below_one_lot"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"price": 0, "atr": 2, "equity": 100000},
        {"price": 10, "atr": -1, "equity": 100000},
        {"price": 10, "atr": 2, "equity": 0},
        {"price": None, "atr": 2, "equity": 100000},
        {"price": "abc", "atr": 2, "equity": 100000},
    ],
)
def test_invalid_inputs_fail_closed_zero(kwargs):
    result = atr_kelly_position_size(**kwargs)
    assert result["shadow"] is True
    assert result["shares"] == 0
    assert result["reason"] == "invalid_input"
    assert result["planned_risk"] == 0.0
