"""MarketRegimeFilter 基础 mixin：__init__ 参数与缓存状态初始化。"""

from .contracts import _MarketRegimeFilterContract
from .enums import Regime


class _BaseMixin(_MarketRegimeFilterContract):
    """参数与缓存状态初始化"""

    def __init__(
        self,
        ma_fast: int = 50,
        ma_slow: int = 200,
        adx_period: int = 14,
        adx_threshold: float = 22.0,
        roc_period: int = 20,
        roc_bull_threshold: float = 0.02,
        roc_bear_threshold: float = -0.02,
    ):
        self.ma_fast = ma_fast
        self.ma_slow = ma_slow
        self.adx_period = adx_period
        self.adx_threshold = adx_threshold
        self.roc_period = roc_period
        self.roc_bull_threshold = roc_bull_threshold
        self.roc_bear_threshold = roc_bear_threshold

        # 缓存上次分类结果
        self._last_regime: Regime = Regime.OSCILLATE
        self._last_position_mult: float = 0.5
        self._last_ma_fast_val: float = float("nan")
        self._last_ma_slow_val: float = float("nan")
        self._last_adx_val: float = float("nan")
