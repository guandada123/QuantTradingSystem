"""research_backtest_r1.py 纯函数单测（2027-01-02 独立审计 F6 补测）。

覆盖 _limit / _exit_return（含跌停顺延与停牌返回 None）/ _trade_cost；
不连库、不跑 main（main 需 DATABASE_URL 与行情库）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "research_backtest_r1", ROOT / "scripts" / "research_backtest_r1.py"
)
rb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rb)


def test_limit_board_by_prefix():
    assert rb._limit("600000.SH") == 0.10
    assert rb._limit("300001.SZ") == 0.20
    assert rb._limit("301001.SZ") == 0.20


def test_exit_return_normal():
    closes = [10.0, 10.5, 10.8, 11.0]
    h = [[0, 0, 100]] * 4
    r = rb._exit_return(h, closes, 0.10, 4, 0, 2)
    assert abs(r - (10.8 / 10.0 - 1)) < 1e-12


def test_exit_return_limit_down_rolls_forward():
    # k=1 当天 -10% 跌停 → 顺延到 t=2
    closes = [10.0, 9.0, 9.5]
    h = [[0, 0, 100]] * 3
    r = rb._exit_return(h, closes, 0.10, 3, 0, 1)
    assert abs(r - (9.5 / 10.0 - 1)) < 1e-12


def test_exit_return_suspended_returns_none():
    h = [[0, 0, 0]] * 3
    assert rb._exit_return(h, [10.0, 10.0, 10.0], 0.10, 3, 0, 1) is None


def test_trade_cost_zero_and_formula():
    assert rb._trade_cost(1e8, 0.02, 0.0) == 0.0
    order = 20000.0
    exp = (
        max(rb.COMM_RATE, rb.COMM_MIN / order)
        + rb.SPREAD_BPS / 10000.0
        + rb.IMPACT_Y * 0.02 * (order / 1e8) ** 0.5
    ) * 2 + rb.STAMP
    assert abs(rb._trade_cost(1e8, 0.02, order) - exp) < 1e-12
