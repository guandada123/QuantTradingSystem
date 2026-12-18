"""A3 回归：期末清仓不得绕过 T+1 / 停牌零量 / 跌停；不可卖则保留持仓并按可观测价计量。

修复前（F2）：`_finalize_bt_positions` 在最后一日模拟后对所有持仓调用
`_execute_sell(..., force=True)`：
  - 当日买入的持仓当日强卖（违反 T+1）
  - 末日零成交（停牌）仍按收盘价成交（幽灵卖单）
  - 末日跌停仍按跌停价卖出（无法成交）
  - 末日无行情行时 `_sync_final_nav` 用 `cost_price` 兜底（不是可观测价）

修复后：只有可卖持仓才在末日收盘清仓；其余持仓保留，最后一日净值按末日收盘价
（或该标的最后一个可用收盘价）计量，与现金账一致。
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine


def _trading_days(n: int, start: date = date(2024, 3, 1)) -> list[str]:
    out: list[str] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    return out


# 24 根 bar 下标：20=20240329, 21=20240401, 22=20240402, 23=20240403（最后一日）
IDX_0329, IDX_0401, IDX_0402, IDX_0403 = 20, 21, 22, 23


def _bars(overrides: dict[str, dict] | None = None) -> list[dict]:
    dates = _trading_days(24)
    bars = [
        {
            "trade_date": d,
            "open": 100.0,
            "close": 100.0,
            "high": 100.5,
            "low": 99.5,
            "vol": 1_000_000,
        }
        for d in dates
    ]
    base = {
        "20240329": {"open": 100.0, "close": 101.0},
        "20240401": {"open": 100.0, "close": 98.0},
        "20240402": {"open": 103.0, "close": 103.0},
        "20240403": {"open": 103.0, "close": 103.0},
    }
    for day, patch in {**base, **(overrides or {})}.items():
        for row in bars:
            if row["trade_date"] == day:
                row.update(patch)
    return bars


def _run(bars: list[dict], signals: dict[int, int]):
    cfg = BacktestConfig(
        ts_codes=["000001.SZ"],
        strategies=["ma-cross"],
        start_date="20240301",
        end_date="20240430",
        initial_cash=100000.0,
    )
    eng = EnhancedBacktestEngine(cfg)
    sig_list = [0] * len(bars)
    for idx, value in signals.items():
        sig_list[idx] = value
    eng.generate_signals = lambda df_data, strategy, params=None: list(sig_list)
    return eng, eng.run(data={"000001.SZ": bars}, benchmark_data=[])


def test_last_day_buy_is_not_force_sold_same_day_t1():
    # 4/2 收盘 BUY → 4/3（末日）开盘 103 成交，当日不得强卖（T+1）
    eng, r = _run(_bars(), {IDX_0402: 1})
    assert [(t.date, t.direction) for t in r.trades] == [("20240403", "BUY")]
    assert "000001.SZ" in eng.positions
    assert r.equity_curve[-1]["value"] == pytest.approx(
        eng.cash + eng.positions["000001.SZ"]["qty"] * 103.0, rel=1e-12
    )


def test_last_day_suspended_position_is_kept_and_marked_at_last_close():
    # 4/1 开盘买入；末日 4/3 vol=0（停牌）不得按收盘价卖出
    bars = _bars({"20240403": {"open": 103.0, "close": 103.0, "vol": 0}})
    eng, r = _run(bars, {IDX_0329: 1})
    assert [t.direction for t in r.trades] == ["BUY"]
    assert "000001.SZ" in eng.positions
    assert r.equity_curve[-1]["value"] == pytest.approx(
        eng.cash + eng.positions["000001.SZ"]["qty"] * 103.0, rel=1e-12
    )


def test_last_day_limit_down_position_is_kept_and_marked_at_last_close():
    # 4/1 开盘买入；4/2 收 103；末日 4/3 收 92（<= 103*0.902 跌停）不得卖出
    bars = _bars({"20240403": {"open": 103.0, "close": 92.0, "low": 92.0, "high": 103.0}})
    eng, r = _run(bars, {IDX_0329: 1})
    assert [t.direction for t in r.trades] == ["BUY"]
    assert "000001.SZ" in eng.positions
    assert r.equity_curve[-1]["value"] == pytest.approx(
        eng.cash + eng.positions["000001.SZ"]["qty"] * 92.0, rel=1e-12
    )


def test_sync_final_nav_without_last_day_row_uses_last_observable_close_not_cost():
    cfg = BacktestConfig(ts_codes=["000001.SZ"], initial_cash=100000.0)
    eng = EnhancedBacktestEngine(cfg)
    eng.cash = 90000.0
    eng.positions = {
        "000001.SZ": {
            "qty": 100,
            "cost_price": 50.0,
            "buy_commission": 0.0,
            "buy_date": "20240401",
        }
    }
    eng.buy_date_map = {"000001.SZ": "20240401"}
    eng.daily_values = [{"date": "20240403", "nav": 0.0, "value": 0.0}]
    date_index = {
        "20240402": {
            "000001.SZ": {
                "trade_date": "20240402",
                "open": 80.0,
                "close": 80.0,
                "high": 80.0,
                "low": 80.0,
                "vol": 1000,
            }
        },
        "20240403": {},
    }
    common_dates = ["20240402", "20240403"]

    eng._finalize_bt_positions(date_index, common_dates, [])
    assert "000001.SZ" in eng.positions  # 末日无行 → 不可卖，不清仓

    eng._sync_final_nav(date_index, common_dates)
    # 用最后可观测收盘价 80（而不是成本价 50）
    assert eng.daily_values[-1]["value"] == pytest.approx(90000.0 + 100 * 80.0, rel=1e-12)
    assert eng.daily_values[-1]["nav"] == pytest.approx(0.98, rel=1e-12)
