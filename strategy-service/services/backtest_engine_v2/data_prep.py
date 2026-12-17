"""回测引擎数据准备 mixin：行情/基准准备、日期与信号索引、市场状态过滤索引。"""

from __future__ import annotations

from shared.structured_log import get_logger

from ..market_regime import MarketRegimeFilter
from .contracts import _BacktestEngineContract

logger = get_logger("services.backtest_engine_v2")


class _DataPrepMixin(_BacktestEngineContract):
    """数据准备与索引构建"""

    def _prepare_bt_data(
        self,
        data: dict[str, list[dict]] | None,
        benchmark_data: list[dict] | None,
    ) -> tuple[dict[str, list[dict]], list[dict]]:
        """准备回测数据：自动获取行情和基准数据"""
        if data is None:
            data = {}
            for ts_code in self.config.ts_codes:
                market_data = self.fetch_market_data(
                    ts_code, self.config.start_date, self.config.end_date
                )
                if market_data:
                    data[ts_code] = market_data
                    logger.debug(
                        "BacktestEngine: 获取行情数据",
                        ts_code=ts_code,
                        records=len(market_data),
                    )
            logger.info(
                "BacktestEngine: 行情数据就绪",
                stocks=len(data),
                ts_codes=",".join(data.keys()),
            )

        if benchmark_data is None:
            benchmark_data = self.fetch_benchmark_data(self.config.start_date, self.config.end_date)
            logger.debug(
                "BacktestEngine: 基准数据就绪",
                benchmark=self.config.benchmark,
                records=len(benchmark_data) if benchmark_data else 0,
            )
        return data, benchmark_data

    def _build_bt_indices(
        self,
        data: dict[str, list[dict]],
        strategy_params: dict[str, dict],
    ) -> tuple[list[str], dict[str, dict[str, dict]], dict[str, dict[str, int]]]:
        """构建回测日期索引和信号索引

        Returns:
            (common_dates, date_index, signal_index)
        """
        # 生成各标的各策略的信号
        all_signals: dict[str, dict[str, list[int]]] = {}
        total_signals = 0
        for ts_code, market_data in data.items():
            all_signals[ts_code] = {}
            for strategy in self.config.strategies:
                params = strategy_params.get(strategy, {})
                signals = self.generate_signals(market_data, strategy, params)
                all_signals[ts_code][strategy] = signals
                total_signals += sum(1 for s in signals if s != 0)

        # 找到所有标的的公共交易日
        date_sets = []
        for ts_code, market_data in data.items():
            dates = [d["trade_date"] for d in market_data]
            date_sets.append(set(dates))

        if not date_sets:
            return [], {}, {}

        common_dates = (
            sorted(set.intersection(*date_sets)) if len(date_sets) > 1 else sorted(date_sets[0])
        )

        logger.debug(
            "BacktestEngine: 信号索引就绪",
            stocks=len(data),
            strategies=",".join(self.config.strategies),
            total_dates=len(common_dates),
            total_signals=total_signals,
            avg_signals_per_stock=round(total_signals / max(len(data), 1), 1),
        )

        # 建立日期到数据的索引
        date_index: dict[str, dict[str, dict]] = {}
        for ts_code, market_data in data.items():
            for row in market_data:
                d = row["trade_date"]
                if d not in date_index:
                    date_index[d] = {}
                date_index[d][ts_code] = row

        # 信号索引 {ts_code: {date: signal}}
        # 2026-12-17 修复：多策略同日信号原用「最后写入者胜」—— 顺序依赖、非确定性：
        # ma-cross=+1 与 macd=-1 同日时，谁在 strategies 列表后面谁生效（同一数据
        # 换策略顺序会得到不同收益）。改为按日聚合：同向取该方向，反向冲突置 0
        # （宁可错过不可做错），单策略行为完全不变。
        signal_index: dict[str, dict[str, int]] = {}
        for ts_code, market_data in data.items():
            signal_index[ts_code] = {}
            by_date: dict[str, set[int]] = {}
            for strategy in self.config.strategies:
                sigs = all_signals[ts_code][strategy]
                for idx, row in enumerate(market_data):
                    if idx < len(sigs) and sigs[idx] != 0:
                        by_date.setdefault(row["trade_date"], set()).add(sigs[idx])
            for d, vals in by_date.items():
                signal_index[ts_code][d] = vals.pop() if len(vals) == 1 else 0

        return common_dates, date_index, signal_index

    def _build_regime_index(
        self,
        data: dict[str, list[dict]],
        benchmark_data: list[dict] | None = None,
    ) -> dict[str, dict[str, float]]:
        """构建市场状态仓位乘数索引

        对每个标的，逐日判定当前市场状态，输出动态仓位乘数。
        regime_per_stock=True → 使用个股自身数据判定
        regime_per_stock=False → 使用基准指数判定（需要 benchmark_data）

        Returns:
            {ts_code: {date: position_mult}}
        """
        cfg = self.config
        regime_index: dict[str, dict[str, float]] = {}

        if cfg.regime_per_stock or not benchmark_data:
            # 模式A: 按个股自身趋势判定
            for ts_code, market_data in data.items():
                regime_index[ts_code] = {}
                closes = [float(r["close"]) for r in market_data]
                highs = [float(r.get("high", r["close"])) for r in market_data]
                lows = [float(r.get("low", r["close"])) for r in market_data]
                volumes = [float(r.get("vol", 0)) for r in market_data]

                rf = MarketRegimeFilter(
                    ma_fast=cfg.regime_ma_fast,
                    ma_slow=cfg.regime_ma_slow,
                    adx_threshold=cfg.regime_adx_threshold,
                )

                for i in range(len(market_data)):
                    date = market_data[i]["trade_date"]
                    if i < cfg.regime_ma_slow:  # 数据不足，默认全仓
                        regime_index[ts_code][date] = 1.0
                        continue
                    regime = rf.classify(
                        closes[: i + 1], highs[: i + 1], lows[: i + 1], volumes[: i + 1]
                    )
                    regime_index[ts_code][date] = MarketRegimeFilter.get_position_mult(regime)

            logger.debug(
                "BacktestEngine: 市场状态过滤就绪（按个股）",
                mode="per_stock",
                stocks=len(regime_index),
                ma_fast=cfg.regime_ma_fast,
                ma_slow=cfg.regime_ma_slow,
                adx_threshold=cfg.regime_adx_threshold,
            )
        else:
            # 模式B: 按基准指数判定（统一乘数应用于所有股票）
            regime_index_all: dict[str, float] = {}
            bench_closes = [float(r["close"]) for r in benchmark_data]
            bench_highs = [float(r.get("high", r["close"])) for r in benchmark_data]
            bench_lows = [float(r.get("low", r["close"])) for r in benchmark_data]

            rf = MarketRegimeFilter(
                ma_fast=cfg.regime_ma_fast,
                ma_slow=cfg.regime_ma_slow,
                adx_threshold=cfg.regime_adx_threshold,
            )

            for i in range(len(benchmark_data)):
                date = benchmark_data[i]["trade_date"]
                if i < cfg.regime_ma_slow:
                    regime_index_all[date] = 1.0
                    continue
                regime = rf.classify(
                    bench_closes[: i + 1], bench_highs[: i + 1], bench_lows[: i + 1]
                )
                regime_index_all[date] = MarketRegimeFilter.get_position_mult(regime)

            for ts_code in data:
                regime_index[ts_code] = dict(regime_index_all)

            logger.debug(
                "BacktestEngine: 市场状态过滤就绪（按基准指数）",
                mode="benchmark",
                benchmark=cfg.benchmark,
                days=len(regime_index_all),
                stocks=len(regime_index),
                ma_fast=cfg.regime_ma_fast,
                ma_slow=cfg.regime_ma_slow,
            )

        return regime_index
