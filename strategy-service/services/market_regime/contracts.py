"""MarketRegimeFilter 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``MarketRegimeFilter`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from .enums import Regime


class _MarketRegimeFilterContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 MarketRegimeFilter 覆盖）"""

    # 由 _BaseMixin.__init__ 赋值
    ma_fast: int
    ma_slow: int
    adx_period: int
    adx_threshold: float
    roc_period: int
    roc_bull_threshold: float
    roc_bear_threshold: float
    _last_regime: Regime
    _last_position_mult: float
    _last_ma_fast_val: float
    _last_ma_slow_val: float
    _last_adx_val: float

    def classify(
        self,
        closes: list[float],
        highs: list[float] | None = None,
        lows: list[float] | None = None,
        volumes: list[float] | None = None,
    ) -> Regime:
        raise NotImplementedError

    @staticmethod
    def _calc_slope(series: list[float], window: int = 5) -> float:
        raise NotImplementedError
