"""独立账本 Decimal 重算对账（3-6，2026-12-19）。

**独立于撮合/订单代码**：本模块不导入 `TradeExecutor` / `simulation` / `backtest_engine_v2`
的任何代码，只用 `Decimal` 按公开成本公式从成交记录字段独立重算，再与记录值逐项比对。
因此改坏手续费、印花税、滑点或回合盈亏公式（例如漏扣买入佣金、佣金最低 5 元失效、
卖出漏印花税、滑点方向写反）都会在 `mismatches` 里暴露。

独立口径（与当前 A2/A3 引擎的公开公式一致，但此处**另行实现**）：
- 成交额 = 成交价 × 数量
- 佣金 = max(成交额 × commission_rate, min_commission=5.0)（买卖双向）
- 印花税（仅卖出）= 成交额 × stamp_tax
- 滑点成本 = |成交价 − 原价| × 数量；原价反推：BUY `成交价/(1+slippage)`、SELL `成交价/(1-slippage)`
- 回合盈亏（卖出结算）= 卖出净收入 − (买入成交额 + 买入佣金)
- 现金：初始 − 买入(成交额+佣金) + 卖出(成交额−佣金−印花税)

容差默认 0.01 元（覆盖浮点存储误差）；对账**只读**，不修改回测结果。
每次 `EnhancedBacktestEngine.run()` 结束后自动自检，结果写入
`BacktestResult.ledger_reconciliation`；不一致时记录 warning 并在 API/持久化中透出。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

DEFAULT_TOLERANCE = Decimal("0.01")
DEFAULT_MIN_COMMISSION = Decimal("5")
_CENT = Decimal("0.01")


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _dec(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _money(value: Decimal) -> float:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def reconcile_trades(
    trades: list[Any] | None,
    *,
    initial_cash: float,
    commission_rate: float,
    stamp_tax: float,
    slippage: float,
    min_commission: float = 5.0,
    tolerance: float = 0.01,
    expected_final_cash: float | None = None,
) -> dict[str, Any]:
    """独立重算成交账本并与回测记录逐项比对，返回对账结果字典。"""
    tol = _dec(tolerance)
    min_comm = _dec(min_commission)
    comm_rate = _dec(commission_rate)
    stamp = _dec(stamp_tax)
    slip = _dec(slippage)
    cash = _dec(initial_cash)
    start_cash = cash

    checks: dict[str, bool] = {
        "direction": True,
        "amount": True,
        "commission": True,
        "tax": True,
        "slippage_cost": True,
        "pnl": True,
        "position": True,
        "final_cash": True,
    }
    mismatches: list[dict[str, Any]] = []
    positions: dict[str, dict[str, Decimal]] = {}

    def _record_mismatch(
        index: int, trade: Any, field: str, recorded: Decimal, recomputed: Decimal
    ) -> None:
        checks[field] = False
        mismatches.append(
            {
                "index": index,
                "date": str(_field(trade, "date", "") or ""),
                "ts_code": str(_field(trade, "ts_code", "") or ""),
                "field": field,
                "recorded": float(recorded),
                "recomputed": float(recomputed),
                "diff": float(recorded - recomputed),
            }
        )

    trade_list = list(trades or [])
    for index, trade in enumerate(trade_list):
        direction = str(_field(trade, "direction", "") or "").upper()
        if direction not in ("BUY", "SELL"):
            checks["direction"] = False
            mismatches.append(
                {
                    "index": index,
                    "date": str(_field(trade, "date", "") or ""),
                    "ts_code": str(_field(trade, "ts_code", "") or ""),
                    "field": "direction",
                    "recorded": direction,
                    "recomputed": "BUY/SELL",
                    "diff": None,
                }
            )
            continue
        ts_code = str(_field(trade, "ts_code", "") or "")
        price = _dec(_field(trade, "price", 0))
        qty = _dec(_field(trade, "quantity", 0))
        amount_calc = price * qty

        recorded_amount = _dec(_field(trade, "amount", 0))
        if abs(recorded_amount - amount_calc) > tol:
            _record_mismatch(index, trade, "amount", recorded_amount, amount_calc)

        commission_calc = max(amount_calc * comm_rate, min_comm)
        recorded_commission = _dec(_field(trade, "commission", 0))
        if abs(recorded_commission - commission_calc) > tol:
            _record_mismatch(index, trade, "commission", recorded_commission, commission_calc)

        tax_calc = amount_calc * stamp if direction == "SELL" else Decimal("0")
        recorded_tax = _dec(_field(trade, "tax", 0))
        if abs(recorded_tax - tax_calc) > tol:
            _record_mismatch(index, trade, "tax", recorded_tax, tax_calc)

        recorded_slippage = _field(trade, "slippage_cost")
        if recorded_slippage is not None:
            if direction == "BUY":
                raw_price = price / (1 + slip) if (1 + slip) != 0 else price
            else:
                raw_price = price / (1 - slip) if slip != 1 else price
            slippage_calc = abs(price - raw_price) * qty
            recorded_slip_dec = _dec(recorded_slippage)
            if abs(recorded_slip_dec - slippage_calc) > tol:
                _record_mismatch(index, trade, "slippage_cost", recorded_slip_dec, slippage_calc)

        if direction == "BUY":
            cash -= amount_calc + commission_calc
            pos = positions.setdefault(ts_code, {"qty": Decimal("0"), "cost": Decimal("0")})
            pos["qty"] += qty
            pos["cost"] += amount_calc + commission_calc
        else:
            net_revenue = amount_calc - commission_calc - tax_calc
            cash += net_revenue
            pos = positions.setdefault(ts_code, {"qty": Decimal("0"), "cost": Decimal("0")})
            if pos["qty"] < qty:
                checks["position"] = False
                mismatches.append(
                    {
                        "index": index,
                        "date": str(_field(trade, "date", "") or ""),
                        "ts_code": ts_code,
                        "field": "position",
                        "recorded": float(pos["qty"]),
                        "recomputed": float(pos["qty"] - qty),
                        "diff": float(qty),
                    }
                )
            pos["qty"] -= qty
            recorded_pnl = _field(trade, "pnl")
            if recorded_pnl is not None and pos["qty"] <= 0:
                pnl_calc = net_revenue - pos["cost"]
                recorded_pnl_dec = _dec(recorded_pnl)
                if abs(recorded_pnl_dec - pnl_calc) > tol:
                    _record_mismatch(index, trade, "pnl", recorded_pnl_dec, pnl_calc)
                pos["cost"] = Decimal("0")

    if expected_final_cash is not None:
        expected = _dec(expected_final_cash)
        if abs(cash - expected) > tol:
            checks["final_cash"] = False
            mismatches.append(
                {
                    "index": len(trade_list),
                    "date": "",
                    "ts_code": "",
                    "field": "final_cash",
                    "recorded": float(expected),
                    "recomputed": float(cash),
                    "diff": float(expected - cash),
                }
            )

    residual = {ts: int(pos["qty"]) for ts, pos in positions.items() if pos["qty"] != Decimal("0")}
    return {
        "ok": not mismatches,
        "trades_checked": len(trade_list),
        "tolerance": float(tol),
        "initial_cash": _money(start_cash),
        "ledger_final_cash": _money(cash),
        "ledger_realized_pnl": _money(cash - start_cash),
        "residual_positions": residual,
        "checks": checks,
        "mismatches": mismatches[:50],
        "mismatch_count": len(mismatches),
    }
