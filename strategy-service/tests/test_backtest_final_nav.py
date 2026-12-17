"""期末清仓后的净值必须把清仓成本计入最后一日（收益曲线与现金账一致）。

修复前：`_finalize_bt_positions` 在最后一日模拟之后强制清仓，滑点/印花税/佣金
已从现金扣除并写入成交记录，但最后一条 daily_values 是清仓前按收盘价市值记录的
→ total_return 高于实际现金（本例多算 55.97），回撤/年化/夏普同口径偏差。
"""

from __future__ import annotations

import pytest
from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine


def _bars(n: int = 80):
    """确定性走势：先横盘再上涨，保证期末仍持仓。"""
    bars = []
    px = 1000
    for i in range(n):
        if i >= n - 20:
            px = int(px * 1.01)
        bars.append(
            {
                "trade_date": f"2024{(i // 28) + 1:02d}{(i % 28) + 1:02d}",
                "open": px / 100,
                "close": px / 100,
                "high": px / 100 + 0.5,
                "low": px / 100 - 0.5,
                "vol": 1_000_000,
            }
        )
    return bars


def _run():
    cfg = BacktestConfig(
        ts_codes=["000001.SZ"],
        strategies=["ma-cross"],
        start_date="20240101",
        end_date="20241231",
        initial_cash=100000.0,
    )
    eng = EnhancedBacktestEngine(cfg)
    res = eng.run(data={"000001.SZ": _bars()}, benchmark_data=[])
    return eng, res


def test_final_nav_equals_cash_after_forced_liquidation():
    eng, res = _run()
    assert res.trades and res.trades[-1].direction == "SELL", "用例需以强制清仓收尾"
    assert eng.positions == {}
    assert res.equity_curve[-1]["value"] == pytest.approx(eng.cash, rel=1e-12)
    assert res.equity_curve[-1]["nav"] == pytest.approx(eng.cash / 100000.0, rel=1e-12)
    # total_return 必须与最后一日净值同一口径
    assert res.total_return == pytest.approx(res.equity_curve[-1]["nav"] - 1.0, rel=1e-12)


def test_final_nav_sync_is_noop_when_flat_at_end():
    """期末空仓时最后一日净值不应被改动。"""
    cfg = BacktestConfig(ts_codes=["000001.SZ"], strategies=["ma-cross"], initial_cash=100000.0)
    eng = EnhancedBacktestEngine(cfg)
    data = _bars()
    # 走完一次买卖后不再持仓：直接验证 cash == 最后 value 的恒等关系
    res = eng.run(data={"000001.SZ": data[:30]}, benchmark_data=[])
    if not eng.positions:
        assert res.equity_curve[-1]["value"] == pytest.approx(eng.cash, rel=1e-12)
