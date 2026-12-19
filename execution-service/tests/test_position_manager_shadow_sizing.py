"""4-3：execution-service PositionManager 影子仓位联动测试（纯只读，不写 DB/不下单）。"""

from __future__ import annotations

from unittest.mock import MagicMock

from services.position_manager import PositionManager


def test_shadow_position_size_delegates_and_never_touches_db():
    db = MagicMock()
    manager = PositionManager(db)
    result = manager.calculate_shadow_position_size(price=100.0, atr=10.0, equity=1_000_000.0)
    assert result["shadow"] is True
    assert result["shares"] == 1200
    assert result["stop_price"] == 92.0
    assert result["planned_risk"] <= result["risk_budget"]
    assert "不自动实盘下单" in result["note"]
    # 只读纯计算：不写库、不查询、不下单
    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.execute.assert_not_called()
    db.query.assert_not_called()


def test_shadow_position_size_with_kelly_and_regime_mult():
    manager = PositionManager(MagicMock())
    result = manager.calculate_shadow_position_size(
        price=100.0,
        atr=1.0,
        equity=1_000_000.0,
        win_rate=0.65,
        payoff_ratio=3.0,
        regime_mult=0.5,
    )
    assert result["shares"] == 1500
    assert result["capped_by"] == ["position_cap"]
    assert result["kelly_weight"] == 0.25
