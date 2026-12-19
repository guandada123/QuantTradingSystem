"""Kelly + ATR 仓位测算（4-3，2026-12-19）—— **默认影子值，不自动实盘下单**。

规则（全部可解释，阈值与 `shared/risk_config.py` 既有风控口径对齐）：
- 单笔风险上限：`risk_budget = equity × account_risk_pct`，默认 `account_risk_pct = 1%`；
- 止损距离：`stop_distance = min(atr × atr_mult, price × stop_loss_cap_pct)`，
  即 `2×ATR` 与既有 **−8% 止损** 取更紧者（保证单笔最大止损不宽于 −8%），`stop_price = price − stop_distance`；
- 按风险反推股数：`shares_risk = risk_budget / stop_distance`；
- 单票仓位上限：`shares_cap = equity × max_position_pct × clamp(regime_mult,0,1) / price`
  （`max_position_pct` 默认 30%，对齐 RiskConfig.max_position_ratio；`regime_mult` 可接 4-2 情绪乘数）；
- Kelly 上限（给出 win_rate / payoff_ratio 时启用）：
  `kelly = max(0, win_rate − (1−win_rate)/payoff_ratio)`（`payoff_ratio = 平均盈利/平均亏损`），
  取 `kelly_fraction × kelly` 并封顶 `kelly_max_weight`(默认 25%)，`shares_kelly = equity × w_kelly / price`；
- 取三者最小值后按 **A 股整手 100 股向下取整**：`lots = floor(shares/100)`，`shares = lots × 100`；
- 输出 `planned_risk = shares × stop_distance`（必 ≤ risk_budget）、`weight = shares × price / equity`
  （必 ≤ 生效仓位上限）。

输入非法（price/atr/equity ≤0 或非数值）→ fail-closed 返回 0 股与 `reason="invalid_input"`，不抛异常。
所有返回均带 `shadow=True` 与说明：仅研究/风控对照，不接实盘自动下单，实际下单仍走 A1 回执契约。
"""

from __future__ import annotations

from typing import Any

LOT_SIZE = 100
DEFAULT_ACCOUNT_RISK_PCT = 0.01  # 单笔风险 ≤ 账户 1%
DEFAULT_ATR_MULT = 2.0  # ATR 2× 止损
DEFAULT_STOP_LOSS_CAP_PCT = 0.08  # 既有 −8% 止损上限
DEFAULT_MAX_POSITION_PCT = 0.30  # 对齐 RiskConfig.max_position_ratio
DEFAULT_KELLY_MAX_WEIGHT = 0.25
DEFAULT_KELLY_FRACTION = 0.5
_SHADOW_NOTE = (
    "默认影子值：仅供研究/风控对照，不自动实盘下单；实际下单仍走 A1 回执契约，"
    "止损与仓位上限与 shared/risk_config.py 既有口径对齐"
)


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def kelly_fraction(
    win_rate: float | None,
    payoff_ratio: float | None,
    *,
    fraction: float = DEFAULT_KELLY_FRACTION,
    max_weight: float = DEFAULT_KELLY_MAX_WEIGHT,
) -> float:
    """Kelly 仓位权重：max(0, p − (1−p)/b) × fraction，截断到 [0, max_weight]。"""
    p = _num(win_rate)
    b = _num(payoff_ratio)
    if p is None or b is None or b <= 0 or p < 0 or p > 1:
        return 0.0
    raw = p - (1.0 - p) / b
    if raw <= 0:
        return 0.0
    return min(max_weight, raw * max(0.0, fraction))


def atr_kelly_position_size(
    *,
    price: float,
    atr: float,
    equity: float,
    win_rate: float | None = None,
    payoff_ratio: float | None = None,
    regime_mult: float = 1.0,
    account_risk_pct: float = DEFAULT_ACCOUNT_RISK_PCT,
    atr_mult: float = DEFAULT_ATR_MULT,
    stop_loss_cap_pct: float = DEFAULT_STOP_LOSS_CAP_PCT,
    max_position_pct: float = DEFAULT_MAX_POSITION_PCT,
    kelly_max_weight: float = DEFAULT_KELLY_MAX_WEIGHT,
    kelly_scale: float = DEFAULT_KELLY_FRACTION,
) -> dict[str, Any]:
    """测算影子仓位（股数/权重/止损价/风险额），不产生任何订单。"""
    p = _num(price)
    a = _num(atr)
    e = _num(equity)
    if p is None or a is None or e is None or p <= 0 or a <= 0 or e <= 0:
        return {
            "shadow": True,
            "reason": "invalid_input",
            "shares": 0,
            "lots": 0,
            "weight": 0.0,
            "planned_risk": 0.0,
            "risk_budget": 0.0,
            "stop_price": None,
            "stop_distance": None,
            "note": _SHADOW_NOTE,
        }
    mult_raw = _num(regime_mult)
    mult = 1.0 if mult_raw is None else max(0.0, min(1.0, mult_raw))

    risk_budget = e * max(0.0, account_risk_pct)
    atr_stop_distance = a * max(0.0, atr_mult)
    stop_cap_distance = p * max(0.0, stop_loss_cap_pct)
    # 取更紧者：保证止损不宽于既有 −8% 规则；ATR 为 0 的退化情况由正数校验挡住
    stop_distance = min(atr_stop_distance, stop_cap_distance)
    shares_by_risk = risk_budget / stop_distance if stop_distance > 0 else 0.0
    effective_position_cap = max(0.0, max_position_pct) * mult
    shares_by_position_cap = e * effective_position_cap / p

    kelly_weight = kelly_fraction(
        win_rate,
        payoff_ratio,
        fraction=kelly_scale,
        max_weight=kelly_max_weight,
    )
    shares_by_kelly = e * kelly_weight / p if kelly_weight > 0 else None

    candidates = {
        "risk": shares_by_risk,
        "position_cap": shares_by_position_cap,
    }
    if shares_by_kelly is not None:
        candidates["kelly"] = shares_by_kelly
    capped_by = sorted(
        name for name, value in candidates.items() if abs(value - min(candidates.values())) < 1e-9
    )
    raw_shares = max(0.0, min(candidates.values()))
    lots = int(raw_shares // LOT_SIZE)
    shares = lots * LOT_SIZE
    weight = (shares * p) / e if e > 0 else 0.0
    planned_risk = shares * stop_distance
    reason = "ok" if shares > 0 else "below_one_lot"
    return {
        "shadow": True,
        "reason": reason,
        "shares": shares,
        "lots": lots,
        "weight": round(weight, 6),
        "price": p,
        "stop_distance": round(stop_distance, 4),
        "stop_price": round(p - stop_distance, 4),
        "atr_stop_distance": round(atr_stop_distance, 4),
        "stop_cap_distance": round(stop_cap_distance, 4),
        "planned_risk": round(planned_risk, 2),
        "risk_budget": round(risk_budget, 2),
        "risk_pct_of_equity": round(planned_risk / e, 6) if e > 0 else 0.0,
        "kelly_weight": round(kelly_weight, 6),
        "effective_position_cap": round(effective_position_cap, 6),
        "regime_mult": mult,
        "candidates": {name: round(value, 4) for name, value in candidates.items()},
        "capped_by": capped_by,
        "rules": {
            "account_risk_pct": account_risk_pct,
            "atr_mult": atr_mult,
            "stop_loss_cap_pct": stop_loss_cap_pct,
            "max_position_pct": max_position_pct,
            "kelly_max_weight": kelly_max_weight,
            "kelly_fraction": kelly_scale,
            "lot_size": LOT_SIZE,
        },
        "note": _SHADOW_NOTE,
    }
