"""
技术指标计算模块（门面）
独立纯函数集合，无状态依赖，可独立测试。
提供 EnhancedBacktestEngine 和 SimpleBacktestEngine 共享的指标计算能力。

Supported indicators:
- calculate_ma: 简单移动平均线（前缀和 O(n) 加速）
- calculate_volume_ma: 成交量移动平均线
- calculate_bollinger: 布林带（中轨/上轨/下轨）
- calculate_atr: 平均真实波幅（Wilder 平滑）
- calculate_rsi: RSI 相对强弱指标（Wilder 平滑法）
- calculate_macd: MACD 指标（DIF / DEA / 柱状线）
- calculate_kdj: KDJ 随机指标（K / D / J 三线）
- calculate_adx: ADX/DMI 平均趋向指标（+DI / -DI / ADX）
- calculate_obv: OBV 能量潮指标

实现拆分至：
- ma.py：calculate_ma / calculate_volume_ma（及 _cached_ma / _cached_volume_ma）
- volatility.py：calculate_bollinger（及 _cached_bollinger）/ calculate_atr
- momentum.py：calculate_rsi / calculate_macd / calculate_kdj（及对应 _cached_*）
- trend.py：calculate_adx（及 _cached_adx）
- volume.py：calculate_obv（及 _cached_obv，复用 ma._cached_ma）

外部导入路径 ``services.indicators.{calculate_*, _cached_*}`` 保持不变。
"""

from __future__ import annotations

from .ma import _cached_ma, _cached_volume_ma, calculate_ma, calculate_volume_ma
from .momentum import (
    _cached_kdj,
    _cached_macd,
    _cached_rsi,
    calculate_kdj,
    calculate_macd,
    calculate_rsi,
)
from .trend import _cached_adx, calculate_adx
from .volatility import _cached_bollinger, calculate_atr, calculate_bollinger
from .volume import _cached_obv, calculate_obv

__all__ = [
    "_cached_adx",
    "_cached_bollinger",
    "_cached_kdj",
    "_cached_ma",
    "_cached_macd",
    "_cached_obv",
    "_cached_rsi",
    "_cached_volume_ma",
    "calculate_adx",
    "calculate_atr",
    "calculate_bollinger",
    "calculate_kdj",
    "calculate_ma",
    "calculate_macd",
    "calculate_obv",
    "calculate_rsi",
    "calculate_volume_ma",
]
