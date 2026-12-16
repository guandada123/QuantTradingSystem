"""技术指标 — 量能类：OBV 能量潮（复用均线 LRU 缓存）。"""

from __future__ import annotations

import functools

from .ma import _cached_ma

# ============================================================
# OBV — 能量潮指标（On-Balance Volume）
# 反映量价关系，用于检测量价背离
# ============================================================


def calculate_obv(
    closes: list[float],
    volumes: list[float],
    obv_period: int = 20,
) -> tuple[list[float], list[float]]:
    """计算 OBV 及其移动平均线

    OBV = 累计量：上涨日 +vol，下跌日 -vol，平盘不变
    返回 (obv, obv_ma) — obv_ma 用于观察背离

    Args:
        closes: 收盘价序列
        volumes: 成交量序列
        obv_period: OBV 均线周期，默认 20

    Returns:
        (obv, obv_ma) 二元组
    """
    obv_t, ma_t = _cached_obv(tuple(closes), tuple(volumes), obv_period)
    return list(obv_t), list(ma_t)


@functools.lru_cache(maxsize=64)
def _cached_obv(
    closes: tuple[float, ...],
    volumes: tuple[float, ...],
    obv_period: int = 20,
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    n = len(closes)
    obv = [0.0] * n

    for i in range(1, n):
        if closes[i] > closes[i - 1]:
            obv[i] = obv[i - 1] + volumes[i]
        elif closes[i] < closes[i - 1]:
            obv[i] = obv[i - 1] - volumes[i]
        else:
            obv[i] = obv[i - 1]

    # OBV 均线
    obv_ma = list(_cached_ma(tuple(obv), obv_period))

    return tuple(obv), tuple(obv_ma)
