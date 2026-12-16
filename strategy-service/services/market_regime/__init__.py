"""
市场状态过滤器 — L1 架构（最高杠杆优化，门面）

核心功能：
  根据价格趋势、趋势强度、动量确认，判定当前市场状态，
  输出仓位系数供策略引擎进行动态仓位管理。

判定流程（三级判定）：
  1. 趋势方向：MA50 vs MA200 的相对位置 + 斜率
  2. 趋势强度：ADX(14) 过滤弱趋势/震荡
  3. 动量确认：短期 ROC + 成交量配合

状态输出（三档）：
  BULL (1.0):   MA50 > MA200 + 上升趋势 → 全仓开火
  OSCILLATE (0.5): MA50 ≈ MA200 + 低ADX → 半仓谨慎
  BEAR (0.25):  MA50 < MA200 + 下降趋势 → 25%或空仓

用法示例：
    >>> from services.market_regime import MarketRegimeFilter, Regime
    >>> rf = MarketRegimeFilter()
    >>> regime = rf.classify(closes, highs, lows, volumes)
    >>> mult = rf.get_position_mult(regime)
    >>> print(regime, mult)  # Regime.BULL, 1.0

实现拆分至：
- enums.py：Regime 市场状态枚举
- indicators.py：_calc_sma / _calc_adx / _calc_roc
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- base.py：_BaseMixin（__init__ 参数与缓存状态初始化）
- classifier.py：_ClassifierMixin（classify / classify_fast / get_position_mult /
  _calc_slope / get_last_state）

外部导入路径 ``services.market_regime.{MarketRegimeFilter, Regime, _calc_sma, _calc_adx,
_calc_roc}`` 保持不变。
"""

from __future__ import annotations

from .base import _BaseMixin
from .classifier import _ClassifierMixin
from .enums import Regime
from .indicators import _calc_adx, _calc_roc, _calc_sma

__all__ = [
    "MarketRegimeFilter",
    "Regime",
    "_calc_adx",
    "_calc_roc",
    "_calc_sma",
]


class MarketRegimeFilter(_BaseMixin, _ClassifierMixin):
    """市场状态过滤器

    对任意价格序列进行状态判定，输出 BULL / OSCILLATE / BEAR。

    Parameters
    ----------
    ma_fast : int
        快速均线周期（默认 50）
    ma_slow : int
        慢速均线周期（默认 200）
    adx_period : int
        ADX 计算周期（默认 14）
    adx_threshold : float
        强趋势 ADX 阈值（默认 22）
    roc_period : int
        ROC 计算周期（默认 20）
    roc_bull_threshold : float
        确认牛市的 ROC 下限（默认 0.02, 即 2%）
    roc_bear_threshold : float
        确认熊市的 ROC 上限（默认 -0.02）
    """
