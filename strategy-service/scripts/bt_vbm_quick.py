#!/usr/bin/env python3
"""Quick VBM backtest - inline"""

import sys
from datetime import date, timedelta
from pathlib import Path

_SERVICE_DIR = Path(__file__).resolve().parent.parent
_REPO_DIR = _SERVICE_DIR.parent
sys.path.insert(0, str(_SERVICE_DIR))
sys.path.insert(0, str(_REPO_DIR))

from services.backtest_engine_v2 import BacktestConfig, EnhancedBacktestEngine

DEFAULT_LOOKBACK_DAYS = 365


def default_date_range(today: date | None = None) -> tuple[str, str]:
    """默认回测区间：截止当日向前 365 天（YYYYMMDD）。"""
    end = today or date.today()
    return (end - timedelta(days=DEFAULT_LOOKBACK_DAYS)).strftime("%Y%m%d"), end.strftime("%Y%m%d")


START_DATE, END_DATE = default_date_range()

codes = [
    "002049.SZ",
    "600498.SH",
    "000725.SZ",
    "600522.SH",
    "002601.SZ",
    "600206.SH",
    "000001.SZ",
    "000333.SZ",
    "002415.SZ",
    "600519.SH",
    "601318.SH",
    "000858.SZ",
    "600036.SH",
    "600276.SH",
    "600887.SH",
    "600570.SH",
    "600585.SH",
    "600893.SH",
    "601899.SH",
    "002230.SZ",
    "300750.SZ",
    "688981.SH",
]

results = []
for code in codes:
    c = BacktestConfig(
        ts_codes=[code], strategies=["vbm"], start_date=START_DATE, end_date=END_DATE
    )
    r = EnhancedBacktestEngine(c).run()
    results.append(
        {
            "code": code,
            "total_return": r.total_return,
            "sharpe": r.sharpe_ratio,
            "max_dd": r.max_drawdown,
            "win_rate": r.win_rate,
            "total_trades": r.total_trades,
            "profit_factor": r.profit_factor,
        }
    )
    print(
        f"  {code}: return={r.total_return * 100:+.2f}% sharpe={r.sharpe_ratio:.3f} trades={r.total_trades}",
        flush=True,
    )

avg_ret = sum(r["total_return"] for r in results) / len(results) * 100
avg_sharpe = sum(r["sharpe"] for r in results) / len(results)
pos = sum(1 for r in results if r["total_return"] > 0)
print("\n=== VBM Summary ===")
print(f"Avg Return: {avg_ret:+.2f}%")
print(f"Avg Sharpe: {avg_sharpe:.3f}")
print(f"Positive: {pos}/{len(results)} ({pos / len(results) * 100:.0f}%)")
print(f"Total trades: {sum(r['total_trades'] for r in results)}")
print(f"Avg trades/stock: {sum(r['total_trades'] for r in results) / len(results):.1f}")
