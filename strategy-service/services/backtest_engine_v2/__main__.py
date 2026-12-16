"""真实行情自检入口：python -m services.backtest_engine_v2"""

import logging

from . import BacktestConfig, EnhancedBacktestEngine

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    print("=" * 60)
    print("EnhancedBacktestEngine V2 - 真实行情自检")
    print("=" * 60)

    config = BacktestConfig(
        ts_codes=["000333.SZ"],
        strategies=["ma-cross"],
        start_date="20250612",
        end_date="20260612",
        initial_cash=100000,
        slippage=0.001,
        commission_rate=0.00025,
        stamp_tax=0.001,
        enable_t1=True,
        enable_limit=True,
    )
    engine = EnhancedBacktestEngine(config)
    result = engine.run()

    print(f"  标的: {config.ts_codes[0]}")
    print("  数据源: 腾讯财经 → 东方财富 → DataService")
    print(f"  净值曲线: {len(result.equity_curve)} 条")
    print(f"  总收益率: {result.total_return:.4f} ({result.total_return * 100:.2f}%)")
    print(f"  年化收益: {result.annual_return:.4f} ({result.annual_return * 100:.2f}%)")
    print(f"  夏普比率: {result.sharpe_ratio:.4f}")
    print(f"  最大回撤: {result.max_drawdown:.4f} ({result.max_drawdown * 100:.2f}%)")
    print(f"  总交易: {result.total_trades} 次")
