"""技术指标 — 均线类：MA / Volume MA（含 LRU 缓存）。"""

from __future__ import annotations

import functools

# ============================================================
# MA — 简单移动平均线（LRU 缓存版）
# ============================================================


def calculate_ma(prices: list[float], period: int) -> list[float]:
    """计算简单移动平均线（O(n) 滑动窗口，前缀和加速）
    内部通过 lru_cache 避免同参数重复计算。

    Args:
        prices: 价格序列
        period: 均线周期

    Returns:
        移动平均线列表，前 period-1 个值为 NaN
    """
    return list(_cached_ma(tuple(prices), period))


@functools.lru_cache(maxsize=256)
def _cached_ma(prices: tuple[float, ...], period: int) -> tuple[float, ...]:
    """LRU 缓存的 MA 实现（tuple 入参/出参以支持哈希）"""
    n = len(prices)
    if period <= 0:
        # 2026-12-17：与「输出与输入等长」契约对齐（原返回空 tuple）
        return tuple(float("nan") for _ in range(n))
    if n < period:
        # 2026-12-17 修复：短输入原返回 period-1 个 NaN（可能比输入还长），
        # 与「输出与输入等长、前 period-1 位为 NaN」契约不一致。
        return tuple(float("nan") for _ in range(n))

    ma: list[float] = [float("nan")] * (period - 1)

    prefix = [0.0]
    for p in prices:
        prefix.append(prefix[-1] + p)

    for i in range(period - 1, n):
        avg = (prefix[i + 1] - prefix[i + 1 - period]) / period
        ma.append(avg)

    return tuple(ma)


# ============================================================
# Volume MA — 成交量移动平均线
# ============================================================


def calculate_volume_ma(volumes: list[float], period: int = 20) -> list[float]:
    """计算成交量移动平均线（O(n) 前缀和加速）

    Args:
        volumes: 成交量序列
        period: 均线周期，默认20

    Returns:
        成交量移动平均线列表，前 period-1 个值为 NaN
    """
    return list(_cached_volume_ma(tuple(volumes), period))


@functools.lru_cache(maxsize=128)
def _cached_volume_ma(volumes: tuple[float, ...], period: int) -> tuple[float, ...]:
    """LRU 缓存的成交量 MA 实现"""
    n = len(volumes)
    if period <= 0:
        return tuple(float("nan") for _ in range(n))
    if n < period:
        return tuple(float("nan") for _ in range(n))

    result: list[float] = [float("nan")] * (period - 1)

    prefix = [0.0]
    for v in volumes:
        prefix.append(prefix[-1] + v)

    for i in range(period - 1, n):
        avg = (prefix[i + 1] - prefix[i + 1 - period]) / period
        result.append(avg)

    return tuple(result)
