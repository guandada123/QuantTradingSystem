"""回合盈亏（TradeRecord.pnl）必须包含买入佣金，与现金账口径一致。"""

from __future__ import annotations

import pytest
from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine


def _engine() -> EnhancedBacktestEngine:
    cfg = BacktestConfig(
        ts_codes=["000001.SZ"],
        strategies=["ma-cross"],
        initial_cash=100000.0,
        slippage=0.0,
        commission_rate=0.0003,
        stamp_tax=0.001,
        position_size=1.0,
        max_positions=1,
    )
    return EnhancedBacktestEngine(cfg)


def test_sell_pnl_deducts_buy_commission():
    eng = _engine()
    eng._execute_buy("000001.SZ", 10.0, "20240101")
    buy = eng.trades[-1]
    eng._execute_sell("000001.SZ", 11.0, "20240102")
    sell = eng.trades[-1]

    assert buy.amount == pytest.approx(95000.0)
    assert buy.commission == pytest.approx(28.5)
    expected = sell.amount - sell.commission - sell.tax - (buy.amount + buy.commission)
    assert sell.pnl == pytest.approx(expected)
    assert sell.pnl == pytest.approx(9335.65)


def test_sell_pnl_equals_cash_delta_for_round_trip():
    eng = _engine()
    eng._execute_buy("000001.SZ", 10.0, "20240101")
    eng._execute_sell("000001.SZ", 11.0, "20240102")
    sell = eng.trades[-1]
    # 单次完整回合后现金增量必须等于该回合 pnl（买入佣金不能漏记）
    assert eng.cash - 100000.0 == pytest.approx(sell.pnl)
