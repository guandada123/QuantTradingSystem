"""EnhancedBacktestEngine 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法与状态。
这里集中声明跨 mixin 调用到的成员签名与实例属性，供类型检查（mypy）识别；
运行期均由对应 mixin 或门面类 ``EnhancedBacktestEngine`` 覆盖，不会执行到
``raise NotImplementedError``。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.data_service import DataService

    from ..data_fetcher import DataFetcher
    from ..performance_calc import PerformanceCalculator
    from ..trade_executor import TradeExecutor
    from .models import BacktestConfig, BacktestResult, TradeRecord


class _BacktestEngineContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 EnhancedBacktestEngine 覆盖）"""

    # 由门面类 EnhancedBacktestEngine.__init__ / _reset_state 赋值
    config: BacktestConfig
    cash: float
    positions: dict[str, dict]
    buy_date_map: dict[str, str]
    trades: list[TradeRecord]
    daily_values: list[dict]
    total_trade_amount: float
    _executor: TradeExecutor
    _perf: PerformanceCalculator
    _data_fetcher: DataFetcher
    _data_service_ref: DataService | None

    def _get_data_service(self) -> DataService | None:
        raise NotImplementedError

    def apply_slippage(self, price: float, direction: str) -> float:
        raise NotImplementedError

    def calc_commission(self, amount: float) -> float:
        raise NotImplementedError

    def calc_tax(self, amount: float, direction: str) -> float:
        raise NotImplementedError

    def check_t1(self, ts_code: str, trade_date: str) -> bool:
        raise NotImplementedError

    def check_limit(self, close: float, prev_close: float) -> tuple[bool, bool]:
        raise NotImplementedError

    def check_suspended(self, volume: float) -> bool:
        raise NotImplementedError

    def generate_signals(
        self, df_data: list[dict], strategy: str, params: dict | None = None
    ) -> list[int]:
        raise NotImplementedError

    def fetch_market_data(self, ts_code: str, start_date: str, end_date: str) -> list[dict]:
        raise NotImplementedError

    def fetch_benchmark_data(self, start_date: str, end_date: str) -> list[dict]:
        raise NotImplementedError

    def run(
        self,
        data: dict[str, list[dict]] | None = None,
        benchmark_data: list[dict] | None = None,
        strategy_params: dict[str, dict] | None = None,
    ) -> BacktestResult:
        raise NotImplementedError
