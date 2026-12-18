"""A2 回归：signal[t] 必须在下一根可交易 bar 开盘价成交（禁止同 bar 收盘成交）。

反例序列（24 根合成交易日，2024-03-01 ~ 2024-04-03）：
  2024-03-29 close=101 → BUY 信号
  2024-04-01 open=100, close=98 → 应在 4/1 开盘 100 成交（不是 3/29 收盘 101）；
                                  当日收盘生成 SELL 信号
  2024-04-02 open=103 → SELL 应在 4/2 开盘 103 成交（不是 4/1 收盘 98）

同时覆盖 Q2 默认撮合规则的边界：末日信号不成交、停牌顺延、涨停买不到、跌停卖不出。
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


# 24 根 bar 下标：20=20240329, 21=20240401, 22=20240402, 23=20240403
IDX_0329, IDX_0401, IDX_0402, IDX_0403 = 20, 21, 22, 23


def _bars(overrides: dict[str, dict] | None = None) -> list[dict]:
    dates = _trading_days(24)
    assert (dates[IDX_0329], dates[IDX_0401], dates[IDX_0402]) == (
        "20240329",
        "20240401",
        "20240402",
    )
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


def test_signal_executes_at_next_open_not_signal_bar_close():
    bars = _bars()
    eng, r = _run(bars, {IDX_0329: 1, IDX_0401: -1})
    assert [(t.date, t.direction) for t in r.trades] == [
        ("20240401", "BUY"),
        ("20240402", "SELL"),
    ]
    buy, sell = r.trades
    assert buy.price == pytest.approx(100.0 * (1 + eng.config.slippage), rel=1e-12)
    assert sell.price == pytest.approx(103.0 * (1 - eng.config.slippage), rel=1e-12)
    # 显式反例：不得再按信号日收盘价 101（买）/ 98（卖）成交
    assert buy.price != pytest.approx(101.0 * (1 + eng.config.slippage), rel=1e-9)
    assert sell.price != pytest.approx(98.0 * (1 - eng.config.slippage), rel=1e-9)
    assert eng.positions == {}


def test_last_bar_signal_has_no_next_bar_and_never_fills():
    eng, r = _run(_bars(), {IDX_0403: 1})
    assert r.trades == []
    assert eng.positions == {}


def test_suspended_next_bar_defers_order_to_next_tradable_open():
    bars = _bars({"20240401": {"open": 100.0, "close": 98.0, "vol": 0}})
    eng, r = _run(bars, {IDX_0329: 1})
    buy = r.trades[0]
    assert (buy.date, buy.direction) == ("20240402", "BUY")
    assert buy.price == pytest.approx(103.0 * (1 + eng.config.slippage), rel=1e-12)
    assert all(t.date != "20240401" for t in r.trades)


def test_limit_up_open_blocks_buy_and_order_expires():
    # 4/1 开盘 111 相对前收 101 为 +9.9%（>= 1.098 阈值）→ 买不到，且该笔作废不追单
    bars = _bars({"20240401": {"open": 111.0, "close": 111.0}})
    eng, r = _run(bars, {IDX_0329: 1})
    assert r.trades == []
    assert eng.positions == {}


def test_limit_down_open_blocks_sell_then_position_waits_for_liquidation():
    # 4/2 开盘 85 相对前收 98 为 -13.3%（<= 0.902 阈值）→ 卖不出；
    # 该笔作废，持仓保留到最后一日强平（4/3 收盘 92）
    bars = _bars(
        {"20240402": {"open": 85.0, "close": 92.0}, "20240403": {"open": 92.0, "close": 92.0}}
    )
    eng, r = _run(bars, {IDX_0329: 1, IDX_0401: -1})
    assert [(t.date, t.direction) for t in r.trades] == [
        ("20240401", "BUY"),
        ("20240403", "SELL"),
    ]
    assert all(t.date != "20240402" for t in r.trades)
