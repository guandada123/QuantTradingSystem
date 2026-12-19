"""回测前体检 bt_quality_guard（5-4，2026-12-19）—— 仅拦截明显坏数据。

三项检查（阈值可配置，见 `QualityThresholds`）：
1. **非正成交量**：`vol/volume <= 0` 的 bar → error `non_positive_volume`（停牌占位/坏数据）；
2. **量能塌缩**：最近 `collapse_window`（默认 5）根的中位量 vs 之前 `baseline_window`（默认 20）
   根中位量，比值 < `collapse_ratio`（默认 0.10）→ error `volume_collapse`（流动性枯竭/灌库截断）；
3. **单日涨跌 > `max_abs_daily_return`（默认 32%）**：收盘环比收益绝对值超过 A 股最宽 30%
   （留 2% 容差）→ error `extreme_daily_move`（疑似复权口径错位/单位错误；新股首日/复牌可用
   `allow_extreme_dates` 显式豁免）。

`block=True`（默认）时存在 error → `action="block"`；`block=False` 仅告警 `action="warn"`；
无 error → `action="pass"`。`ok` 始终表示「无 error」。空标的/bar 不足时安全跳过对应检查。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from statistics import median
from typing import Any


@dataclass(frozen=True)
class QualityThresholds:
    max_abs_daily_return: float = 0.32
    collapse_window: int = 5
    baseline_window: int = 20
    collapse_ratio: float = 0.10
    min_volume: float = 0.0


DEFAULT_THRESHOLDS = QualityThresholds()


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _volume(bar: dict[str, Any]) -> float | None:
    for key in ("vol", "volume"):
        if key in bar:
            return _f(bar.get(key))
    return None


def _sorted_bars(bars: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    rows = [b for b in (bars or []) if isinstance(b, dict)]
    return sorted(rows, key=lambda b: str(b.get("trade_date") or "").replace("-", ""))


def check_backtest_data(
    bars_by_code: dict[str, list[dict[str, Any]]] | None,
    *,
    thresholds: QualityThresholds | None = None,
    block: bool = True,
    allow_extreme_dates: set[str] | list[str] | None = None,
) -> dict[str, Any]:
    """对回测输入做体检，返回 issues 与 pass/warn/block 动作。"""
    th = thresholds or DEFAULT_THRESHOLDS
    allowed_dates = {str(d).replace("-", "") for d in (allow_extreme_dates or [])}
    issues: list[dict[str, Any]] = []
    codes_checked = 0
    bars_checked = 0

    for ts_code, raw_bars in (bars_by_code or {}).items():
        bars = _sorted_bars(raw_bars)
        if not bars:
            continue
        codes_checked += 1
        bars_checked += len(bars)
        volumes: list[float] = []
        prev_close: float | None = None
        for idx, bar in enumerate(bars):
            day = str(bar.get("trade_date") or "").replace("-", "")
            vol = _volume(bar)
            if vol is not None:
                volumes.append(vol)
                if vol <= th.min_volume:
                    issues.append(
                        {
                            "ts_code": ts_code,
                            "type": "non_positive_volume",
                            "severity": "error",
                            "trade_date": day,
                            "detail": f"vol={vol} <= {th.min_volume}",
                        }
                    )
            close = _f(bar.get("close"))
            if close is not None and prev_close is not None and prev_close > 0 and close > 0:
                ret = close / prev_close - 1.0
                if abs(ret) > th.max_abs_daily_return and day not in allowed_dates:
                    issues.append(
                        {
                            "ts_code": ts_code,
                            "type": "extreme_daily_move",
                            "severity": "error",
                            "trade_date": day,
                            "detail": (
                                f"close {prev_close}→{close} ({ret:+.2%}) "
                                f"超过阈值 ±{th.max_abs_daily_return:.0%}"
                            ),
                        }
                    )
            if close is not None and close > 0:
                prev_close = close
        if len(volumes) >= th.collapse_window + th.baseline_window:
            recent = median(volumes[-th.collapse_window :])
            baseline = median(
                volumes[-(th.collapse_window + th.baseline_window) : -th.collapse_window]
            )
            if baseline > 0 and recent / baseline < th.collapse_ratio:
                issues.append(
                    {
                        "ts_code": ts_code,
                        "type": "volume_collapse",
                        "severity": "error",
                        "trade_date": str(bars[-1].get("trade_date") or "").replace("-", ""),
                        "detail": (
                            f"近 {th.collapse_window} 日中位量 {recent:.0f} / 前 "
                            f"{th.baseline_window} 日中位量 {baseline:.0f} = "
                            f"{recent / baseline:.3f} < {th.collapse_ratio}"
                        ),
                    }
                )

    has_error = bool(issues)
    if has_error and block:
        action = "block"
    elif has_error:
        action = "warn"
    else:
        action = "pass"
    return {
        "ok": not has_error,
        "action": action,
        "blocked": action == "block",
        "issues": issues[:100],
        "issue_count": len(issues),
        "codes_checked": codes_checked,
        "bars_checked": bars_checked,
        "thresholds": asdict(th),
        "note": "仅拦截明显坏数据（vol≤0 / 量能塌缩 / 单日涨跌>阈值）；阈值可配置，疑似真实新股/复牌可用 allow_extreme_dates 豁免",
    }
