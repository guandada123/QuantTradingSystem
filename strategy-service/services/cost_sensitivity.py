"""成本敏感性矩阵（3-5，2026-12-19）。

基于**本次回测已执行成交**（A2/A3 口径的 TradeRecord 列表）按成本公式重算
不同 `commission_rate × slippage` 下的总收益率，输出矩阵与「收益转负临界点」：

- 佣金：`max(amount * commission_rate, 5.0)`（与 `TradeExecutor.calc_commission` 一致，双向收取）
- 印花税：仅卖出 `amount * stamp_tax`（默认 0.001）
- 滑点：买入 `raw_price * (1 + slippage)`、卖出 `raw_price * (1 - slippage)`
- TradeRecord.price 是**已含基础滑点的成交价**，反推原始价：BUY `price/(1+base_slippage)`、
  SELL `price/(1-base_slippage)`

假设与边界（写入结果 `assumption` 字段）：
- **不重跑信号与撮合**：成本变化只改变已执行成交的现金流出/流入，不改变成交时点/数量；
  极端成本下「现金不足导致买不进」的二次效应未建模。
- 结果 = `base_total_return + (新现金净流量 - 基准现金净流量) / initial_cash`。
- 临界点用二分法在单调区间内求 `total_return == 0` 的成本值：
  slippage 搜索上限 0.5（50%），commission 搜索上限 0.05（5%）；区间内未穿越返回 None。
"""

from __future__ import annotations

from typing import Any

DEFAULT_COMMISSION_RATES = (0.0, 0.00025, 0.0005, 0.001, 0.002)
DEFAULT_SLIPPAGES = (0.0, 0.001, 0.002, 0.005, 0.01)
DEFAULT_STAMP_TAX = 0.001
MIN_COMMISSION = 5.0
SLIPPAGE_SEARCH_MAX = 0.5
COMMISSION_SEARCH_MAX = 0.05
_ASSUMPTION = (
    "基于本次已执行成交（A2/A3 口径）按成本公式重算（佣金 max(amount*rate,5)、"
    "印花税卖出计、滑点双向）；不重跑信号与撮合，极端成本下现金约束变化未建模"
)


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _direction(trade: Any) -> str:
    return str(_field(trade, "direction", "") or "").upper()


def _valid_trades(trades: list[Any] | None) -> list[Any]:
    return [t for t in (trades or []) if _direction(t) in ("BUY", "SELL")]


def _raw_price(trade: Any, base_slippage: float) -> float:
    price = float(_field(trade, "price", 0.0) or 0.0)
    if _direction(trade) == "BUY":
        return price / (1.0 + base_slippage)
    if base_slippage < 1.0:
        return price / (1.0 - base_slippage)
    return price


def _cash_flow_at_cost(
    trades: list[Any],
    *,
    commission_rate: float,
    slippage: float,
    stamp_tax: float,
    base_slippage: float,
) -> float:
    total = 0.0
    for trade in trades:
        direction = _direction(trade)
        qty = float(_field(trade, "quantity", 0.0) or 0.0)
        raw = _raw_price(trade, base_slippage)
        if direction == "BUY":
            amount = qty * raw * (1.0 + slippage)
            commission = max(amount * commission_rate, MIN_COMMISSION)
            total -= amount + commission
        else:
            amount = qty * raw * (1.0 - slippage)
            commission = max(amount * commission_rate, MIN_COMMISSION)
            tax = amount * stamp_tax
            total += amount - commission - tax
    return total


def _base_cash_flow(trades: list[Any]) -> float:
    """按引擎记录的成交字段直接汇总基准现金净流量（与引擎口径精确一致）。"""
    total = 0.0
    for trade in trades:
        amount = float(_field(trade, "amount", 0.0) or 0.0)
        commission = float(_field(trade, "commission", 0.0) or 0.0)
        tax = float(_field(trade, "tax", 0.0) or 0.0)
        if _direction(trade) == "BUY":
            total -= amount + commission
        else:
            total += amount - commission - tax
    return total


def cost_adjusted_total_return(
    trades: list[Any] | None,
    *,
    initial_cash: float,
    base_total_return: float,
    base_commission_rate: float,
    base_slippage: float,
    commission_rate: float,
    slippage: float,
    stamp_tax: float = DEFAULT_STAMP_TAX,
) -> float | None:
    """按给定 commission_rate / slippage 重算已执行成交的总收益率。"""
    if initial_cash <= 0:
        return None
    valid = _valid_trades(trades)
    if not valid:
        return base_total_return
    new_cf = _cash_flow_at_cost(
        valid,
        commission_rate=commission_rate,
        slippage=slippage,
        stamp_tax=stamp_tax,
        base_slippage=base_slippage,
    )
    base_cf = _base_cash_flow(valid)
    return base_total_return + (new_cf - base_cf) / initial_cash


def _bisect_zero(fn, lo: float, hi: float, *, iters: int = 80) -> float | None:
    """单调非增函数 fn 在 [lo, hi] 上求零点；无穿越（lo 已负 / hi 仍 >=0）返回 None。"""
    f_lo = fn(lo)
    f_hi = fn(hi)
    if f_lo is None or f_hi is None:
        return None
    if f_lo < 0 or f_hi >= 0:
        return None
    for _ in range(iters):
        mid = (lo + hi) / 2.0
        f_mid = fn(mid)
        if f_mid is None:
            return None
        if f_mid >= 0:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2.0, 8)


def summarize_cost_sensitivity(
    trades: list[Any] | None,
    *,
    initial_cash: float,
    base_total_return: float,
    base_commission_rate: float,
    base_slippage: float,
    stamp_tax: float = DEFAULT_STAMP_TAX,
    commission_grid: tuple[float, ...] | list[float] | None = None,
    slippage_grid: tuple[float, ...] | list[float] | None = None,
) -> dict[str, Any] | None:
    """生成 commission×slippage 敏感性矩阵 + 收益转负临界点。"""
    if initial_cash <= 0:
        return None
    commissions = list(commission_grid if commission_grid is not None else DEFAULT_COMMISSION_RATES)
    slippages = list(slippage_grid if slippage_grid is not None else DEFAULT_SLIPPAGES)
    valid = _valid_trades(trades)
    base_final = initial_cash * (1.0 + base_total_return)
    result: dict[str, Any] = {
        "trades_analyzed": len(valid),
        "base": {
            "commission_rate": base_commission_rate,
            "slippage": base_slippage,
            "stamp_tax": stamp_tax,
            "total_return": round(base_total_return, 6),
            "final_value": round(base_final, 2),
        },
        "grid": {
            "commission_rates": commissions,
            "slippages": slippages,
            "matrix": [],
            "cells": [],
        },
        "break_even": {
            "slippage_at_base_commission": None,
            "commission_at_base_slippage": None,
            "first_negative_cell": None,
            "search_bounds": {
                "slippage_max": SLIPPAGE_SEARCH_MAX,
                "commission_max": COMMISSION_SEARCH_MAX,
            },
        },
        "assumption": _ASSUMPTION,
    }

    def adj(commission_rate: float, slippage: float) -> float:
        value = cost_adjusted_total_return(
            valid,
            initial_cash=initial_cash,
            base_total_return=base_total_return,
            base_commission_rate=base_commission_rate,
            base_slippage=base_slippage,
            commission_rate=commission_rate,
            slippage=slippage,
            stamp_tax=stamp_tax,
        )
        assert value is not None  # noqa: S101 — initial_cash > 0 已在入口校验
        return value

    cells: list[dict[str, Any]] = []
    matrix: list[list[float]] = []
    for slip in slippages:
        row: list[float] = []
        for comm in commissions:
            ret = round(adj(comm, slip), 6)
            row.append(ret)
            cells.append({"commission_rate": comm, "slippage": slip, "total_return": ret})
        matrix.append(row)
    result["grid"]["matrix"] = matrix
    result["grid"]["cells"] = cells

    if not valid:
        result["note"] = "no_executed_trades"
        return result

    negative_cells = sorted(
        (c for c in cells if c["total_return"] < 0),
        key=lambda c: (c["commission_rate"] + c["slippage"], c["commission_rate"], c["slippage"]),
    )
    slip_be = _bisect_zero(
        lambda s: adj(base_commission_rate, s), 0.0, max(SLIPPAGE_SEARCH_MAX, base_slippage * 2)
    )
    comm_be = _bisect_zero(
        lambda c: adj(c, base_slippage), 0.0, max(COMMISSION_SEARCH_MAX, base_commission_rate * 2)
    )
    result["break_even"] = {
        "slippage_at_base_commission": slip_be,
        "commission_at_base_slippage": comm_be,
        "first_negative_cell": negative_cells[0] if negative_cells else None,
        "search_bounds": {
            "slippage_max": max(SLIPPAGE_SEARCH_MAX, base_slippage * 2),
            "commission_max": max(COMMISSION_SEARCH_MAX, base_commission_rate * 2),
        },
    }
    return result
