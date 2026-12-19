"""
增强版回测引擎 V2（子包门面）
支持：滑点模型、T+1限制、涨跌停限制、基准对比、组合回测、Walk-Forward验证
策略：ma-cross / breakout / rsi / macd / kdj

拆分后的子模块：
- models.py：BacktestConfig / TradeRecord / BacktestResult
- contracts.py：跨 mixin 成员契约（仅供类型检查）
- data_prep.py：_DataPrepMixin（数据准备、索引构建、市场状态过滤索引）
- simulation.py：_SimulationMixin（逐日模拟、买卖执行、清仓、净值曲线补充）
- walk_forward.py：_WalkForwardMixin（Walk-Forward、网格搜索、单股入口）
- __main__.py：真实行情自检入口

外部导入路径 ``services.backtest_engine_v2.*`` 保持不变。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from shared.structured_log import get_logger

from .. import (
    signals,  # 模块级策略信号生成
)
from ..data_fetcher import DataFetcher
from ..performance_calc import PerformanceCalculator
from ..trade_executor import TradeExecutor
from .data_prep import _DataPrepMixin
from .models import BacktestConfig, BacktestResult, TradeRecord
from .simulation import _SimulationMixin
from .walk_forward import _WalkForwardMixin

if TYPE_CHECKING:
    from services.data_service import DataService

logger = get_logger(__name__)

__all__ = ["BacktestConfig", "TradeRecord", "BacktestResult", "EnhancedBacktestEngine"]


# ============================================================
# 增强回测引擎
# ============================================================


class EnhancedBacktestEngine(_DataPrepMixin, _SimulationMixin, _WalkForwardMixin):
    """增强版回测引擎 V2

    特性：
    - 真实交易成本模型（滑点 + 佣金 + 印花税）
    - T+1 交易限制
    - 涨跌停限制
    - 基准指数对比
    - 多标的组合回测
    - Walk-Forward 前进分析验证
    - 完善的绩效分析指标
    """

    def __init__(self, config: BacktestConfig = None):
        """初始化回测引擎

        Args:
            config: 回测配置，为 None 时使用默认配置
        """
        self.config = config or BacktestConfig()
        self._executor = TradeExecutor(self.config)
        self._perf = PerformanceCalculator(self.config)
        self._data_fetcher = DataFetcher(self.config, get_data_service=self._get_data_service)
        self._data_service_ref: DataService | None = None
        self._reset_state()

    def _get_data_service(self):
        """延迟初始化 DataService（可选，用于兜底）"""
        if not hasattr(self, "_data_service_ref") or self._data_service_ref is None:
            try:
                from core.config import settings

                from services.data_service import DataService

                self._data_service_ref = DataService(tushare_token=settings.TUSHARE_TOKEN or None)
            except Exception:
                logger.warning(
                    "BacktestEngine: DataService 初始化失败，降级为无兜底模式",
                )
                self._data_service_ref = None  # DataService 不可用时返回 None
        return self._data_service_ref

    @staticmethod
    def _empty_result(msg: str = "") -> BacktestResult:
        """返回空回测结果（用于错误路径，统一格式）

        Args:
            msg: 可选的日志消息，为空时不记日志

        Returns:
            全零的 BacktestResult 实例
        """
        if msg:
            logger.warning("BacktestEngine: %s", msg)
        return BacktestResult()

    def _reset_state(self):
        """重置引擎内部状态"""
        self.cash = self.config.initial_cash
        self.positions: dict[str, dict] = {}  # {ts_code: {qty, cost_price, buy_date}}
        self.buy_date_map: dict[str, str] = {}  # T+1: {ts_code: last_buy_date}
        self.trades: list[TradeRecord] = []
        self.daily_values: list[dict] = []
        self.total_trade_amount: float = 0.0

    # ============================================================
    # 交易成本模型
    # ============================================================

    def apply_slippage(self, price: float, direction: str) -> float:
        """计算滑点后的成交价（委托至 TradeExecutor）"""
        return self._executor.apply_slippage(price, direction)

    def calc_commission(self, amount: float) -> float:
        """计算佣金（委托至 TradeExecutor）"""
        return self._executor.calc_commission(amount)

    def calc_tax(self, amount: float, direction: str) -> float:
        """计算印花税（委托至 TradeExecutor）"""
        return self._executor.calc_tax(amount, direction)

    # ============================================================
    # T+1 与涨跌停限制
    # ============================================================

    def check_t1(self, ts_code: str, trade_date: str) -> bool:
        """检查T+1限制（委托至 TradeExecutor）"""
        return self._executor.check_t1(ts_code, trade_date, self.buy_date_map)

    def check_limit(self, close: float, prev_close: float) -> tuple[bool, bool]:
        """检查涨跌停限制（委托至 TradeExecutor）"""
        return self._executor.check_limit(close, prev_close)

    def check_suspended(self, volume: float) -> bool:
        """停牌/无成交日检查（委托至 TradeExecutor）。True = 不可交易。"""
        return self._executor.check_suspended(volume)

    # ============================================================
    # 技术指标计算
    # ============================================================

    def generate_signals(
        self, df_data: list[dict], strategy: str, params: dict | None = None
    ) -> list[int]:
        """统一策略信号生成接口（委托至 signals.generate_signals）"""
        return signals.generate_signals(df_data, strategy, params)

    # ---- 行情数据获取 ----

    def fetch_market_data(self, ts_code: str, start_date: str, end_date: str) -> list[dict]:
        """获取历史行情数据（委托至 DataFetcher.fetch_market_data）"""
        return self._data_fetcher.fetch_market_data(ts_code, start_date, end_date)

    def fetch_benchmark_data(self, start_date: str, end_date: str) -> list[dict]:
        """获取基准指数数据（委托至 DataFetcher.fetch_benchmark_data）"""
        return self._data_fetcher.fetch_benchmark_data(start_date, end_date)

    # ============================================================
    # 核心回测逻辑
    # ============================================================

    def run(
        self,
        data: dict[str, list[dict]] | None = None,
        benchmark_data: list[dict] | None = None,
        strategy_params: dict[str, dict] | None = None,
    ) -> BacktestResult:
        """执行回测

        Args:
            data: 行情数据字典 {ts_code: [行情记录列表]}，为 None 时自动获取
            benchmark_data: 基准数据列表，为 None 时自动获取
            strategy_params: 策略参数 {strategy_name: {param: value}}

        Returns:
            BacktestResult 回测结果
        """
        t0 = time.monotonic()
        self._reset_state()
        strategy_params = strategy_params or {}

        # 解析个股最优参数
        if not strategy_params:
            from ..param_grids import get_stock_params

            for s in self.config.strategies:
                for ts_code in self.config.ts_codes:
                    # 组合策略：合并 VWM + BBR 个股参数
                    if s == "combo-vwm-bbr":
                        if s not in strategy_params:
                            strategy_params[s] = {}
                        vwm_sp = get_stock_params(ts_code, "vwm")
                        bbr_sp = get_stock_params(ts_code, "bollinger")
                        if vwm_sp and "vwm_params" not in strategy_params[s]:
                            strategy_params[s]["vwm_params"] = vwm_sp
                        if bbr_sp and "bbr_params" not in strategy_params[s]:
                            strategy_params[s]["bbr_params"] = bbr_sp
                    else:
                        sp = get_stock_params(ts_code, s)
                        if sp:
                            if s not in strategy_params:
                                strategy_params[s] = {}
                            strategy_params[s].update(sp)

        # 1. 数据准备
        t1 = time.monotonic()
        data, benchmark_data = self._prepare_bt_data(data, benchmark_data)
        if not data:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.warning(
                "BacktestEngine: 无可用行情数据",
                duration_ms=round(duration_ms, 1),
            )
            return self._empty_result("无可用行情数据")

        # 2. 构建日期索引和信号索引
        t2 = time.monotonic()
        common_dates, date_index, signal_index = self._build_bt_indices(data, strategy_params)
        if not common_dates:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.warning(
                "BacktestEngine: 无公共交易日，无法回测",
                duration_ms=round(duration_ms, 1),
            )
            return self._empty_result("无公共交易日，无法回测")

        # 2.5 L1 市场状态过滤（v2.3）
        t3 = time.monotonic()
        regime_index = None
        if self.config.regime_filter:
            regime_index = self._build_regime_index(data, benchmark_data)

        # 3. 逐日模拟交易
        t4 = time.monotonic()
        self._run_bt_simulation(data, common_dates, date_index, signal_index, regime_index)

        # 4. 清仓 & 更新净值曲线
        t5 = time.monotonic()
        self._finalize_bt_positions(date_index, common_dates, benchmark_data)
        self._sync_final_nav(date_index, common_dates)

        # 5. 构建回测结果
        bench_nav = self._calc_benchmark_nav(benchmark_data, common_dates)
        self._enrich_equity_curve(bench_nav)
        result = self._build_result(bench_nav)
        # 3-6：每次回测结束做独立 Decimal 账本自检（不导入撮合代码）；不一致仅告警不改变结果
        try:
            from services.ledger_reconcile import reconcile_trades

            reconciliation = reconcile_trades(
                result.trades,
                initial_cash=self.config.initial_cash,
                commission_rate=self.config.commission_rate,
                stamp_tax=self.config.stamp_tax,
                slippage=self.config.slippage,
                expected_final_cash=self.cash,
            )
            result.ledger_reconciliation = reconciliation
            if not reconciliation.get("ok"):
                logger.warning(
                    "BacktestEngine: 独立账本对账不一致 mismatch_count=%d",
                    reconciliation.get("mismatch_count", 0),
                )
        except Exception as exc:  # noqa: BLE001 — 自检失败不影响回测结果
            logger.warning("BacktestEngine: 独立账本对账异常 %s", type(exc).__name__)
            result.ledger_reconciliation = {"ok": False, "error": type(exc).__name__}

        duration_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "BacktestEngine: 回测完成",
            ts_codes=",".join(self.config.ts_codes),
            strategies=",".join(self.config.strategies),
            trade_days=len(common_dates),
            total_trades=result.total_trades,
            total_return=round(result.total_return, 4),
            sharpe=round(result.sharpe_ratio, 4),
            data_prep_ms=round((t2 - t1) * 1000, 1),
            signal_ms=round((t3 - t2) * 1000, 1),
            simulation_ms=round((t5 - t4) * 1000, 1),
            duration_ms=round(duration_ms, 1),
        )
        return result

    def _calc_benchmark_nav(
        self, benchmark_data: list[dict], common_dates: list[str]
    ) -> list[float]:
        """计算基准净值曲线（委托至 PerformanceCalculator）"""
        return self._perf.calc_benchmark_nav(benchmark_data, common_dates)

    def _build_result(self, bench_nav: list[float]) -> BacktestResult:
        """构建回测结果（委托至 PerformanceCalculator）"""
        return self._perf.build_result(
            self.trades, self.daily_values, self.total_trade_amount, self.config
        )
