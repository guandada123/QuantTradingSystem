"""A5：回测口径版本与旧产物失效判定回归测试（不连库）。"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from repositories.backtest_repo import _result_to_dict
from services.backtest_semantics import (
    ENGINE_SEMANTICS_VERSION,
    LEGACY_INVALIDATION_REASON,
    invalidated_reason,
    is_current_semantics,
)
from services.result_persistence import ResultPersistence


def _record(strategy_version: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        backtest_id="00000000-0000-0000-0000-000000000001",
        strategy_name="ma-cross",
        strategy_version=strategy_version,
        ts_code="000001.SZ",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 3, 31),
        initial_cash=100000,
        final_value=100000,
        total_return=0.0,
        annual_return=0.0,
        sharpe_ratio=0.0,
        max_drawdown=0.0,
        win_rate=0.0,
        profit_loss_ratio=0.0,
        total_trades=0,
        winning_trades=0,
        losing_trades=0,
        avg_holding_days=0.0,
        created_at=None,
    )


def test_legacy_rows_are_flagged_without_rewriting():
    legacy = _result_to_dict(_record("2.0"))
    assert legacy["strategy_version"] == "2.0"
    assert legacy["is_current_semantics"] is False
    assert legacy["invalidated_reason"] == LEGACY_INVALIDATION_REASON


def test_current_semantics_rows_are_not_flagged():
    current = _result_to_dict(_record(ENGINE_SEMANTICS_VERSION))
    assert current["strategy_version"] == ENGINE_SEMANTICS_VERSION == "2.1"
    assert current["is_current_semantics"] is True
    assert current["invalidated_reason"] is None


def test_missing_and_unknown_versions_fail_closed():
    assert invalidated_reason(None) == LEGACY_INVALIDATION_REASON
    assert is_current_semantics(None) is False
    assert is_current_semantics("") is False
    assert invalidated_reason("") == "unknown_semantics_version"
    assert is_current_semantics("3.0") is False
    assert invalidated_reason("3.0") == "unknown_semantics_version"


def test_new_result_record_stamps_current_semantics_version():
    result = SimpleNamespace(
        equity_curve=[{"value": 110000}],
        winning_trades=3,
        losing_trades=2,
        avg_hold_days=5.0,
    )
    record = ResultPersistence().build_db_record(
        strategy="ma-cross",
        ts_code="600519.SH",
        start_date="20260101",
        end_date="20260619",
        initial_cash=100000,
        result=result,
        result_dict={
            "metrics": {
                "total_return": 0.1,
                "annual_return": 0.05,
                "sharpe_ratio": 1.5,
                "max_drawdown": -0.1,
                "win_rate": 0.6,
                "profit_loss_ratio": 1.5,
                "total_trades": 5,
            }
        },
    )
    assert record["strategy_version"] == ENGINE_SEMANTICS_VERSION
