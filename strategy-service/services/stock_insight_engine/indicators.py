"""
Stock Insight 技术指标计算模块
价格变化、RSI、最大回撤等指标计算
"""

import logging

import pandas as pd

logger = logging.getLogger(__name__)


def calculate_price_change(df: pd.DataFrame, days: int) -> float:
    """计算价格变化百分比"""
    if len(df) < days:
        return 0.0

    try:
        close_col = "close" if "close" in df.columns else df.columns[-1]
        start_price = float(df.iloc[-days][close_col])
        end_price = float(df.iloc[-1][close_col])

        if start_price > 0:
            return (end_price - start_price) / start_price * 100
    except Exception as e:
        logger.warning("计算收益率失败: %s", e)

    return 0.0


def calculate_rsi(df: pd.DataFrame, period: int = 14) -> float:
    """计算最新一期 RSI（复用 services.indicators.momentum.calculate_rsi 单一实现）。

    2026-12-17 修复：原实现把正/负 delta 分开取均值（忽略平盘日、窗口不对齐），
    与 Wilder RSI 定义不一致；统一走 canonical Wilder 实现并取最后一天。
    """
    if len(df) < period + 1:
        return 50.0

    try:
        close_col = "close" if "close" in df.columns else df.columns[-1]
        prices = [float(x) for x in df[close_col].astype(float).tolist()]

        from services.indicators.momentum import calculate_rsi as calculate_rsi_series

        return float(calculate_rsi_series(prices, period)[-1])
    except Exception as e:
        logger.warning("计算RSI失败: %s", e)
        return 50.0


def calculate_max_drawdown(df: pd.DataFrame) -> float:
    """计算最大回撤"""
    if len(df) < 2:
        return 0.0

    try:
        close_col = "close" if "close" in df.columns else df.columns[-1]
        prices = df[close_col].astype(float).values

        peak = prices[0]
        max_dd = 0.0

        for price in prices:
            peak = max(peak, price)
            dd = (price - peak) / peak * 100
            max_dd = min(max_dd, dd)

        return max_dd
    except Exception as e:
        logger.warning("计算最大回撤失败: %s", e)
        return 0.0
