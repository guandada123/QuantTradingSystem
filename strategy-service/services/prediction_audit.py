"""预测准确度审计（5-2，2026-12-19）：涨停事件 T+1/T+3 净均值。

**性质声明（必须随结果一起读）**：
- **事后统计**：基于历史 `daily_quote` 收盘价识别涨停事件并统计其后 T+N 收益，
  不是前瞻预测验证，也没有控制大盘 beta（未做基准超额）；
- **低样本只标 n、不下结论**：n < min_sample（默认 30）时 verdict 明确
  「样本不足（n=…），暂不支持正预测」；
- **净均值 = 原始 T+N 收益均值 − 单次往返成本**（默认 0.35%：佣金 0.025%×2 +
  印花税 0.1% + 滑点 0.1%×2）；胜率按「净收益 > 0」计；
- **结论只写样本内方向**：净均值 ≤ 0 或 95% CI 下界 ≤ 0 → **「不支持正预测」**；
  即使样本内显著为正，也只是「尚需前瞻验证」，不构成盈利承诺。

涨停判定：收盘价日收益 ≥ 板块涨停幅 − 0.5%（容差四舍五入误差）：
主板 10%、创业板/科创板(300/301/688/689) 20%、北交所(8/4/920) 30%。
局限：ST 5% 未单列（按板块阈值会漏判）；前复权序列按日收益判定。
"""

from __future__ import annotations

from typing import Any

DEFAULT_HORIZONS: tuple[int, ...] = (1, 3)
DEFAULT_ROUND_TRIP_COST_PCT = 0.0035
DEFAULT_MIN_SAMPLE = 30
_SAMPLE_NOTE = (
    "事后统计（历史 daily_quote 收盘价）：低样本仅标 n 不下结论；"
    "结论只表示样本内净均值方向，不是盈利承诺或策略推荐，也未做基准超额/前瞻验证"
)
_LIMITATIONS = (
    "仅按收盘价日收益判定涨停（ST 5% 未单列，按板块阈值处理）",
    "前复权序列按日收益判定，未做除权事件单独剔除",
    "未控制市场整体行情（无基准超额/行业中性化）",
    "95% CI 采用正态近似（均值 ± 1.96×标准误/√n），小样本下偏乐观",
)


def limit_up_threshold(ts_code: str) -> float:
    """涨停判定阈值（收盘日收益 ≥ 板块限幅 − 0.005）。"""
    code = str(ts_code or "").strip().split(".")[0]
    if code.startswith(("300", "301", "688", "689")):
        ratio = 0.20
    elif code.startswith(("8", "4", "920")):
        ratio = 0.30
    else:
        ratio = 0.10
    return ratio - 0.005


def _clean_closes(bars: list[dict[str, Any]]) -> list[tuple[str, float]]:
    rows: dict[str, float] = {}
    for bar in bars or []:
        if not isinstance(bar, dict):
            continue
        day = str(bar.get("trade_date") or "").replace("-", "")
        close_raw = bar.get("close")
        if close_raw is None:
            continue
        try:
            close = float(close_raw)
        except (TypeError, ValueError):
            continue
        if day and close > 0:
            rows[day] = close
    return sorted(rows.items())


def _horizon_stats(
    values: list[float], *, round_trip_cost_pct: float, min_sample: int
) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {
            "n": 0,
            "raw_mean": None,
            "net_mean": None,
            "win_rate": None,
            "median": None,
            "std": None,
            "ci95_net": None,
            "verdict": "样本不足（n=0），暂不支持正预测",
            "supports_positive_prediction": False,
        }
    raw_mean = sum(values) / n
    net_mean = raw_mean - round_trip_cost_pct
    wins = sum(1 for value in values if value > round_trip_cost_pct)
    sorted_values = sorted(values)
    mid = n // 2
    median = (
        sorted_values[mid] if n % 2 == 1 else (sorted_values[mid - 1] + sorted_values[mid]) / 2.0
    )
    variance = sum((v - raw_mean) ** 2 for v in values) / n
    std = variance**0.5
    se = std / (n**0.5)
    ci_low = net_mean - 1.96 * se
    ci_high = net_mean + 1.96 * se
    if n < min_sample:
        verdict = f"样本不足（n={n} < {min_sample}），暂不支持正预测"
        supports = False
    elif net_mean <= 0:
        verdict = "不支持正预测（样本内净均值为负/零）"
        supports = False
    elif ci_low <= 0:
        verdict = "不支持正预测（样本内净均值为正但 95% 置信区间跨 0）"
        supports = False
    else:
        verdict = "样本内净均值为正，但为事后统计且未经前瞻验证（不构成盈利承诺）"
        supports = True
    return {
        "n": n,
        "raw_mean": round(raw_mean, 6),
        "net_mean": round(net_mean, 6),
        "win_rate": round(wins / n, 4),
        "median": round(median, 6),
        "std": round(std, 6),
        "ci95_net": [round(ci_low, 6), round(ci_high, 6)],
        "verdict": verdict,
        "supports_positive_prediction": supports,
    }


def audit_limit_up_events(
    bars_by_code: dict[str, list[dict[str, Any]]] | None,
    *,
    horizons: tuple[int, ...] | list[int] = DEFAULT_HORIZONS,
    round_trip_cost_pct: float = DEFAULT_ROUND_TRIP_COST_PCT,
    min_sample: int = DEFAULT_MIN_SAMPLE,
) -> dict[str, Any]:
    """审计涨停事件后的 T+N 净均值，输出每周期统计与明确 verdict。"""
    horizon_list = sorted({int(h) for h in horizons if int(h) >= 1}) or list(DEFAULT_HORIZONS)
    values_by_horizon: dict[int, list[float]] = {h: [] for h in horizon_list}
    events_total = 0
    events_by_code: dict[str, int] = {}
    skipped_future: dict[int, int] = dict.fromkeys(horizon_list, 0)
    codes_audited = 0

    for ts_code, bars in (bars_by_code or {}).items():
        closes = _clean_closes(bars)
        if len(closes) < 2:
            continue
        codes_audited += 1
        threshold = limit_up_threshold(ts_code)
        code_events = 0
        for idx in range(1, len(closes)):
            prev_close = closes[idx - 1][1]
            close = closes[idx][1]
            if prev_close <= 0:
                continue
            if close / prev_close - 1.0 < threshold:
                continue
            code_events += 1
            for horizon in horizon_list:
                if idx + horizon < len(closes):
                    values_by_horizon[horizon].append(closes[idx + horizon][1] / close - 1.0)
                else:
                    skipped_future[horizon] += 1
        if code_events:
            events_by_code[ts_code] = code_events
            events_total += code_events

    per_horizon: dict[str, Any] = {}
    for horizon in horizon_list:
        stats = _horizon_stats(
            values_by_horizon[horizon],
            round_trip_cost_pct=round_trip_cost_pct,
            min_sample=min_sample,
        )
        stats["events_skipped_insufficient_future"] = skipped_future[horizon]
        per_horizon[f"T+{horizon}"] = stats

    supports = bool(per_horizon) and all(
        bool(stats["supports_positive_prediction"]) for stats in per_horizon.values()
    )
    if supports:
        overall = "样本内各周期净均值为正，但为事后统计且未经前瞻验证（不构成盈利承诺）"
    else:
        weakest = [
            name for name, stats in per_horizon.items() if not stats["supports_positive_prediction"]
        ]
        overall = f"不支持正预测（{'/'.join(weakest)} 未通过：样本不足/净均值≤0/CI 跨 0）"
    return {
        "events_total": events_total,
        "events_by_code": dict(sorted(events_by_code.items())),
        "codes_audited": codes_audited,
        "horizons": horizon_list,
        "round_trip_cost_pct": round_trip_cost_pct,
        "min_sample": min_sample,
        "per_horizon": per_horizon,
        "supports_positive_prediction": supports,
        "overall_verdict": overall,
        "sample_note": _SAMPLE_NOTE,
        "limitations": list(_LIMITATIONS),
    }
