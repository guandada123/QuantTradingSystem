"""数据可信度评估（4-1，2026-12-19）：trust_score(0–100) + 涨跌停边界校验 + 原始/前复权收益率交叉。

三条可解释规则（阈值全部为模块常量，扣分表公开）：

1. **价格硬完整性**（复用 `price_sanity.bar_problems`）：0/负价、>=9999 哨兵、high<low、
   close 不在 [low, high] → 扣 40 且**越界拦截**（blocked / action=reject）。
2. **涨跌停边界**：按板块取涨跌幅限制——主板 10%、创业板/科创板（300/301/688/689）20%、
   北交所（8/4/920 开头）30%、ST 5%、`no_limit=True` 不设限；涨跌停价用
   `prev_close × (1±ratio)` 四舍五入到分（`Decimal ROUND_HALF_UP`），OHLC 任一字段超出
   限价 ± tolerance(0.01 元) → 扣 30 且**越界拦截**。参考价优先用 bar 的 `pre_close`，
   否则用上一根 close；首根无参考价自动跳过；`skip_dates` 可跳过新股首日/复牌日等无涨跌停日。
3. **原始库 / 前复权库收益率交叉**：两序列按 trade_date 对齐，逐日算 close 环比收益，
   逐日差 `|raw_ret - qfq_ret|`：
   - > `EXTREME_GAP`(50%) → 扣 30 且**越界拦截**（疑似单位/拆股/口径错位）；
   - `GAP_TOLERANCE`(0.5%) < 差 ≤ 50% → 每多一天扣 10、单次最多扣 20（可能是除权除息日，
     只降分不拦截，分数会落 warn）；
   - 共同交易日 < 2 或未提供 `compare_bars` → 扣 10（无法交叉验证）。

分数 = `max(0, 100 - 扣分合计)`；动作：`blocked 或 score < 60 → reject`，
`60 ≤ score < 85 → warn`，`score ≥ 85 且未 blocked → accept`。
本模块只做校验与打分，不修改任何行情数据。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from services.price_sanity import bar_problems

ACCEPT_MIN_SCORE = 85
REJECT_BELOW_SCORE = 60
DEFAULT_TOLERANCE = 0.01  # 元：涨跌停价分位四舍五入误差
GAP_TOLERANCE = 0.005  # 0.5 个百分点：原始/前复权日收益差告警线
EXTREME_GAP = 0.50  # 50%：收益差极端阈值（越界拦截）

DEDUCTION_POINTS: dict[str, int] = {
    "price_integrity": 40,
    "limit_boundary": 30,
    "return_cross_extreme": 30,
    "return_cross_gap_per_day": 10,
    "return_cross_gap_cap": 20,
    "missing_compare": 10,
    "insufficient_bars": 10,
}
_HARD_RULES = ("price_integrity", "limit_boundary", "return_cross_extreme")
_CENT = Decimal("0.01")


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _round2(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def price_limit_ratio(ts_code: str, *, is_st: bool = False, no_limit: bool = False) -> float | None:
    """返回涨跌幅限制比例（None 表示不设限）。规则按代码前缀可解释。"""
    if no_limit:
        return None
    if is_st:
        return 0.05
    code = str(ts_code or "").strip().split(".")[0]
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    if code.startswith(("8", "4", "920")):
        return 0.30
    return 0.10


def limit_prices(prev_close: float, ratio: float) -> tuple[float, float]:
    """按四舍五入到分计算（涨停价, 跌停价）。"""
    prev = Decimal(str(prev_close))
    r = Decimal(str(ratio))
    return float(_round2(prev * (1 + r))), float(_round2(prev * (1 - r)))


def check_limit_boundary(
    bars: list[dict[str, Any]] | None,
    *,
    ts_code: str,
    is_st: bool = False,
    no_limit: bool = False,
    skip_dates: set[str] | list[str] | None = None,
    tolerance: float = DEFAULT_TOLERANCE,
) -> dict[str, Any]:
    """逐 bar 校验 OHLC 是否越过涨跌停边界。"""
    ratio = price_limit_ratio(ts_code, is_st=is_st, no_limit=no_limit)
    skip = {str(d).replace("-", "") for d in (skip_dates or [])}
    violations: list[dict[str, Any]] = []
    skipped: list[str] = []
    checked = 0
    prev_close: float | None = None
    for idx, bar in enumerate(bars or []):
        if not isinstance(bar, dict):
            continue
        trade_date = str(bar.get("trade_date") or "").replace("-", "")
        pre_raw = _f(bar.get("pre_close"))
        close = _f(bar.get("close"))
        reference = pre_raw if pre_raw is not None and pre_raw > 0 else prev_close
        if close is not None and close > 0:
            prev_close = close
        if trade_date and trade_date in skip:
            skipped.append(trade_date)
            continue
        if ratio is None or reference is None or reference <= 0:
            continue
        checked += 1
        upper, lower = limit_prices(reference, ratio)
        for field in ("open", "high", "low", "close"):
            value = _f(bar.get(field))
            if value is None or value <= 0:
                continue
            if value > upper + tolerance:
                violations.append(
                    {
                        "index": idx,
                        "trade_date": trade_date,
                        "field": field,
                        "value": value,
                        "limit": "upper",
                        "limit_price": upper,
                        "ratio": ratio,
                    }
                )
            elif value < lower - tolerance:
                violations.append(
                    {
                        "index": idx,
                        "trade_date": trade_date,
                        "field": field,
                        "value": value,
                        "limit": "lower",
                        "limit_price": lower,
                        "ratio": ratio,
                    }
                )
    return {
        "ratio": ratio,
        "checked_bars": checked,
        "skipped_dates": skipped,
        "violations": violations[:20],
        "violation_count": len(violations),
    }


def _returns_by_date(bars: list[dict[str, Any]] | None) -> dict[str, float]:
    closes: dict[str, float] = {}
    for bar in bars or []:
        if not isinstance(bar, dict):
            continue
        trade_date = str(bar.get("trade_date") or "").replace("-", "")
        close = _f(bar.get("close"))
        if trade_date and close is not None and close > 0:
            closes[trade_date] = close
    dates = sorted(closes)
    returns: dict[str, float] = {}
    for idx in range(1, len(dates)):
        prev_date, cur_date = dates[idx - 1], dates[idx]
        returns[cur_date] = closes[cur_date] / closes[prev_date] - 1.0
    return returns


def cross_check_returns(
    bars: list[dict[str, Any]] | None,
    compare_bars: list[dict[str, Any]] | None,
    *,
    gap_tolerance: float = GAP_TOLERANCE,
    extreme_gap: float = EXTREME_GAP,
) -> dict[str, Any]:
    """原始库与前复权库（或任意两序列）逐日 close 环比收益交叉。"""
    left = _returns_by_date(bars)
    right = _returns_by_date(compare_bars)
    common = sorted(set(left) & set(right))
    gap_days: list[dict[str, Any]] = []
    extreme_days: list[dict[str, Any]] = []
    gaps: list[float] = []
    for day in common:
        gap = abs(left[day] - right[day])
        gaps.append(gap)
        if gap > extreme_gap:
            extreme_days.append(
                {
                    "trade_date": day,
                    "left_return": round(left[day], 6),
                    "right_return": round(right[day], 6),
                    "gap": round(gap, 6),
                }
            )
        elif gap > gap_tolerance:
            gap_days.append(
                {
                    "trade_date": day,
                    "left_return": round(left[day], 6),
                    "right_return": round(right[day], 6),
                    "gap": round(gap, 6),
                }
            )
    return {
        "compared": len(common),
        "gap_days": len(gap_days),
        "extreme_days": len(extreme_days),
        "max_gap": round(max(gaps), 6) if gaps else 0.0,
        "mean_gap": round(sum(gaps) / len(gaps), 6) if gaps else 0.0,
        "samples": (extreme_days + gap_days)[:10],
    }


def evaluate_data_trust(
    bars: list[dict[str, Any]] | None,
    *,
    ts_code: str,
    compare_bars: list[dict[str, Any]] | None = None,
    is_st: bool = False,
    no_limit: bool = False,
    skip_limit_dates: set[str] | list[str] | None = None,
    tolerance: float = DEFAULT_TOLERANCE,
    gap_tolerance: float = GAP_TOLERANCE,
    extreme_gap: float = EXTREME_GAP,
) -> dict[str, Any]:
    """评估一段行情的可信度（0–100）并给出 accept / warn / reject。"""
    rows = list(bars or [])
    deductions: list[dict[str, Any]] = []

    integrity_violations: list[dict[str, Any]] = []
    for idx, bar in enumerate(rows):
        if not isinstance(bar, dict):
            integrity_violations.append(
                {"index": idx, "trade_date": "", "problems": ["bar 非 dict"]}
            )
            continue
        probs = bar_problems(bar)
        if probs:
            integrity_violations.append(
                {
                    "index": idx,
                    "trade_date": str(bar.get("trade_date") or ""),
                    "problems": probs,
                }
            )
    if integrity_violations:
        first = integrity_violations[0]
        deductions.append(
            {
                "rule": "price_integrity",
                "points": DEDUCTION_POINTS["price_integrity"],
                "detail": (
                    f"{len(integrity_violations)} 根 bar 有价格硬问题，"
                    f"例 {first['trade_date']}: {'; '.join(first['problems'][:3])}"
                ),
            }
        )

    limit_result = check_limit_boundary(
        rows,
        ts_code=ts_code,
        is_st=is_st,
        no_limit=no_limit,
        skip_dates=skip_limit_dates,
        tolerance=tolerance,
    )
    if limit_result["violation_count"] > 0:
        first_limit = limit_result["violations"][0]
        side = ">" if first_limit["limit"] == "upper" else "<"
        deductions.append(
            {
                "rule": "limit_boundary",
                "points": DEDUCTION_POINTS["limit_boundary"],
                "detail": (
                    f"{limit_result['violation_count']} 处越过涨跌停边界，例 "
                    f"{first_limit['trade_date']} {first_limit['field']}={first_limit['value']} "
                    f"{side} {first_limit['limit_price']}（ratio={limit_result['ratio']}）"
                ),
            }
        )

    cross: dict[str, Any] = {
        "compared": 0,
        "gap_days": 0,
        "extreme_days": 0,
        "max_gap": 0.0,
        "mean_gap": 0.0,
        "samples": [],
    }
    if compare_bars is not None:
        cross = cross_check_returns(
            rows, compare_bars, gap_tolerance=gap_tolerance, extreme_gap=extreme_gap
        )
        if cross["extreme_days"] > 0:
            sample = cross["samples"][0] if cross["samples"] else {}
            deductions.append(
                {
                    "rule": "return_cross_extreme",
                    "points": DEDUCTION_POINTS["return_cross_extreme"],
                    "detail": (
                        f"{cross['extreme_days']} 天原始/前复权收益率差 > {extreme_gap:.0%}，"
                        f"max_gap={cross['max_gap']:.4f}（例 {sample.get('trade_date')}）"
                    ),
                }
            )
        elif cross["gap_days"] > 0:
            points = min(
                DEDUCTION_POINTS["return_cross_gap_cap"],
                DEDUCTION_POINTS["return_cross_gap_per_day"] * cross["gap_days"],
            )
            deductions.append(
                {
                    "rule": "return_cross_gap",
                    "points": points,
                    "detail": (
                        f"{cross['gap_days']} 天收益率差 > {gap_tolerance:.1%} 且 ≤ {extreme_gap:.0%}"
                        f"（可能除权除息），max_gap={cross['max_gap']:.4f}"
                    ),
                }
            )
        if cross["compared"] < 2:
            deductions.append(
                {
                    "rule": "missing_compare",
                    "points": DEDUCTION_POINTS["missing_compare"],
                    "detail": f"共同交易日仅 {cross['compared']} 天，无法做收益率交叉",
                }
            )
    else:
        deductions.append(
            {
                "rule": "missing_compare",
                "points": DEDUCTION_POINTS["missing_compare"],
                "detail": "未提供前复权对照序列 compare_bars",
            }
        )

    if len(rows) < 2:
        deductions.append(
            {
                "rule": "insufficient_bars",
                "points": DEDUCTION_POINTS["insufficient_bars"],
                "detail": f"有效 bar 数 {len(rows)} < 2",
            }
        )

    score = max(0, 100 - sum(int(d["points"]) for d in deductions))
    blocked = any(d["rule"] in _HARD_RULES for d in deductions)
    if blocked or score < REJECT_BELOW_SCORE:
        action = "reject"
    elif score < ACCEPT_MIN_SCORE:
        action = "warn"
    else:
        action = "accept"
    explanation = "；".join(f"{d['rule']}(-{d['points']}): {d['detail']}" for d in deductions)
    return {
        "trust_score": score,
        "action": action,
        "blocked": blocked,
        "ts_code": ts_code,
        "deductions": deductions,
        "rules": {
            "accept_min_score": ACCEPT_MIN_SCORE,
            "reject_below_score": REJECT_BELOW_SCORE,
            "price_limit_ratio": limit_result["ratio"],
            "tolerance": tolerance,
            "gap_tolerance": gap_tolerance,
            "extreme_gap": extreme_gap,
            "deduction_points": dict(DEDUCTION_POINTS),
        },
        "integrity": {
            "violation_count": len(integrity_violations),
            "violations": integrity_violations[:10],
        },
        "limit_boundary": limit_result,
        "cross_check": cross,
        "explanation": explanation or "全部规则通过",
    }
