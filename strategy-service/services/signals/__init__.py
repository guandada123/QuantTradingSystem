"""
策略信号生成模块（门面）

独立纯函数集合，依赖 indicators 模块的技术指标计算，
生成统一的交易信号：1(买入), -1(卖出), 0(持有)。

模块结构（2026-12 拆分，公共导入路径 services.signals 保持不变）：
  - trend.py       趋势类策略：ma-cross / breakout / macd / adx
  - oscillator.py  摆动类策略：rsi / kdj / bollinger
  - volume.py      量能类策略：vwm / obv
  - volatility.py  波动率与事件突破策略：vbm / vpb
  - combo.py       组合策略：combo-vwm-bbr

支持的策略：
- ma-cross: 双均线金叉/死叉
- breakout: N日高点突破
- rsi: RSI超买超卖
- macd: MACD金叉/死叉
- kdj: KDJ金叉/死叉
- vwm: 成交量加权动量（VWM）
- bollinger: 布林带均值回归（BBR）
- adx: ADX/DMI 趋势强度（+DI/-DI 交叉 + ADX 确认）
- combo-vwm-bbr: VWM + BBR 组合策略（加权投票合并）
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from .combo import _signal_combo_vwm_bbr
from .oscillator import _signal_bollinger, _signal_kdj, _signal_rsi
from .trend import _signal_adx, _signal_breakout, _signal_ma_cross, _signal_macd
from .volatility import _signal_vbm, _signal_vpb
from .volume import _signal_obv, _signal_vwm

logger = logging.getLogger(__name__)

__all__ = ["generate_signals"]

# 私有信号函数同时从各子模块重导出（保持 services.signals.<name> 导入路径兼容）

_COMBO_STRATEGIES = {"combo-vwm-bbr"}

_SIGNAL_DISPATCH: dict[str, Callable[..., Any]] = {
    "ma-cross": _signal_ma_cross,
    "breakout": _signal_breakout,
    "rsi": _signal_rsi,
    "macd": _signal_macd,
    "kdj": _signal_kdj,
    "vwm": _signal_vwm,
    "bollinger": _signal_bollinger,
    "adx": _signal_adx,
    "obv": _signal_obv,
    "vbm": _signal_vbm,
    "vpb": _signal_vpb,
}


def generate_signals(df_data: list[dict], strategy: str, params: dict | None = None) -> list[int]:
    """统一策略信号生成接口

    根据策略类型和参数，对行情数据生成交易信号。

    Args:
        df_data: 行情数据列表，每项包含 close/high/low/vol/trade_date 等字段
        strategy: 策略名称 (ma-cross/breakout/rsi/macd/kdj/vwm/bollinger/adx/obv/vbm/vpb/combo-vwm-bbr)
        params: 策略参数字典

    Returns:
        信号列表，signal in {1(买), -1(卖), 0(持有)}
    """
    params = params or {}
    closes = [float(d["close"]) for d in df_data]
    n = len(closes)
    signals: list[int] = [0] * n

    # 组合策略：需要完整的 df_data（含 vol）
    if strategy in _COMBO_STRATEGIES:
        if strategy == "combo-vwm-bbr":
            return _signal_combo_vwm_bbr(df_data, params)
        logger.warning(f"未知组合策略: {strategy}，返回空信号")
        return signals

    signal_fn = _SIGNAL_DISPATCH.get(strategy)
    if signal_fn is not None:
        if strategy in ("vwm", "obv"):
            volumes = [float(d.get("vol", 0)) for d in df_data]
            signals = signal_fn(closes, volumes, params)
        elif strategy in ("breakout", "kdj", "adx", "vbm", "vpb"):
            highs = [float(d.get("high", d["close"])) for d in df_data]
            lows = [float(d.get("low", d["close"])) for d in df_data]
            if strategy in ("vbm", "vpb"):
                volumes = [float(d.get("vol", 0)) for d in df_data]
                signals = signal_fn(closes, highs, lows, volumes, params)
            elif strategy == "kdj":
                signals = signal_fn(closes, highs, lows, params)
            elif strategy == "adx":
                signals = signal_fn(highs, lows, closes, params)
            else:
                signals = signal_fn(closes, highs, params)
        else:
            signals = signal_fn(closes, params)
    else:
        logger.warning(f"未知策略: {strategy}，返回空信号")

    return signals
