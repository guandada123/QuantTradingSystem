"""信号胜率对账（3-1b，2026-12-19）。

对 `signal_log` 中 BUY/SELL 信号按 `daily_quote` 结算 T+1 / T+3 / T+5：

- **基准**：信号日（`trade_date`）`daily_quote` 收盘价；
- **结算价**：信号日后第 N 个交易日收盘价（按该标的在 `daily_quote` 中**实际存在**的交易日序列，
  不是自然日加法）；
- `raw_return = settle_close / base_close - 1`；
- `adjusted_return = raw_return`（BUY）或 `-raw_return`（SELL，方向正确才为正）；
- `is_win = adjusted_return > 0`（平盘不计胜）；
- 数据不足记 `pending`，基准日缺行情记 `no_data`；唯一约束 `(signal_id, horizon_days)` 幂等，
  新行情入库后由后台任务把 pending/no_data 更新为 settled。

confidence 分档说明（诚实口径）：当前 `signal_log.confidence` 是二值
（`combo_confidence = |combo.signal|`，BUY/SELL 恒为 1.0），因此分档实际只有 `0.8-1.0` 一档；
响应始终给出每档样本量 `n` 并对 `n < min_samples` 标 `low_sample=true`，不得把单档胜率
当作置信度区分能力的证据（待校准 confidence 定义落地后再看分档差异）。
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from models.models import DailyQuote, SignalLog, SignalOutcome
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

HORIZONS: tuple[int, ...] = (1, 3, 5)
_OUTCOME_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "qts.signal-outcomes")
OUTCOME_DEFINITION = (
    "基准=信号日(trade_date) daily_quote 收盘价；结算价=信号日后第 N 个交易日"
    "（按 daily_quote 该标的实际交易日序列）收盘价；raw_return=settle/base-1；"
    "adjusted_return=raw_return(BUY) 或 -raw_return(SELL)；is_win=adjusted_return>0（平盘不计胜）；"
    "数据不足记 pending，基准缺数据记 no_data；唯一约束(signal_id,horizon_days)幂等"
)
CONFIDENCE_NOTE = (
    "当前 signal_log.confidence 为二值（combo_confidence=|combo.signal|，BUY/SELL 恒 1.0），"
    "分档实际只有 0.8-1.0 一档；响应始终报告每档 n，n<min_samples 标 low_sample=true，"
    "不得把单档胜率当作置信度区分能力的证据"
)


def _attr(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def confidence_bucket(confidence: float | None) -> str:
    if confidence is None:
        return "unknown"
    try:
        c = float(confidence)
    except (TypeError, ValueError):
        return "unknown"
    if c < 0.5:
        return "0.0-0.5"
    if c < 0.8:
        return "0.5-0.8"
    if c <= 1.0:
        return "0.8-1.0"
    return "unknown"


def _load_closes(db: Session, ts_codes: set[str]) -> dict[str, list[tuple[date, float]]]:
    result: dict[str, list[tuple[date, float]]] = {ts: [] for ts in ts_codes}
    if not ts_codes:
        return result
    rows: list[Any] = (
        db.query(DailyQuote.ts_code, DailyQuote.trade_date, DailyQuote.close)
        .filter(DailyQuote.ts_code.in_(sorted(ts_codes)))
        .order_by(DailyQuote.ts_code, DailyQuote.trade_date)
        .all()
    )
    for ts_code, trade_date, close in rows:
        if close is None:
            continue
        try:
            close_f = float(close)
        except (TypeError, ValueError):
            continue
        if close_f <= 0:
            continue
        day = _as_date(trade_date)
        if day is None:
            continue
        result.setdefault(str(ts_code), []).append((day, close_f))
    return result


def compute_outcome(signal: Any, closes: list[tuple[date, float]], horizon: int) -> dict[str, Any]:
    """计算单条信号在给定 horizon 的结算结果（纯函数，不访问 DB）。"""
    signal_id = _attr(signal, "signal_id")
    if isinstance(signal_id, str):
        signal_id = uuid.UUID(signal_id)
    trade_date = _as_date(_attr(signal, "trade_date"))
    ts_code = str(_attr(signal, "ts_code") or "")
    direction = str(_attr(signal, "direction") or "").upper()
    confidence_raw = _attr(signal, "confidence")
    try:
        confidence = float(confidence_raw) if confidence_raw is not None else None
    except (TypeError, ValueError):
        confidence = None
    if trade_date is None:
        raise ValueError("signal 缺少 trade_date")
    outcome_id = uuid.uuid5(_OUTCOME_NAMESPACE, f"{signal_id}|{horizon}")
    record: dict[str, Any] = {
        "outcome_id": outcome_id,
        "signal_id": signal_id,
        "horizon_days": horizon,
        "trade_date": trade_date,
        "ts_code": ts_code,
        "strategy_name": str(_attr(signal, "strategy_name") or ""),
        "strategy_version": str(_attr(signal, "strategy_version") or ""),
        "direction": direction,
        "confidence": confidence,
        "base_date": None,
        "base_close": None,
        "settle_date": None,
        "settle_close": None,
        "raw_return": None,
        "adjusted_return": None,
        "is_win": None,
        "status": "no_data",
    }
    base_row = next((row for row in closes if row[0] == trade_date), None)
    if base_row is None:
        return record
    record["base_date"] = trade_date
    record["base_close"] = round(base_row[1], 4)
    future = [row for row in closes if row[0] > trade_date]
    if direction not in ("BUY", "SELL") or len(future) < horizon:
        record["status"] = "pending" if direction in ("BUY", "SELL") else "no_data"
        return record
    settle_date, settle_close = future[horizon - 1]
    raw_return = settle_close / base_row[1] - 1.0
    adjusted = raw_return if direction == "BUY" else -raw_return
    record.update(
        {
            "settle_date": settle_date,
            "settle_close": round(settle_close, 4),
            "raw_return": round(raw_return, 6),
            "adjusted_return": round(adjusted, 6),
            "is_win": adjusted > 0,
            "status": "settled",
        }
    )
    return record


_MUTABLE_FIELDS = (
    "status",
    "direction",
    "strategy_name",
    "strategy_version",
    "confidence",
    "base_date",
    "base_close",
    "settle_date",
    "settle_close",
    "raw_return",
    "adjusted_return",
    "is_win",
)


def _same_value(field: str, old: Any, new: Any) -> bool:
    if old is None and new is None:
        return True
    if old is None or new is None:
        return False
    if field in ("confidence", "base_close", "settle_close", "raw_return", "adjusted_return"):
        try:
            return abs(float(old) - float(new)) < 1e-9
        except (TypeError, ValueError):
            return False
    if isinstance(old, date) and isinstance(new, date):
        return old == new
    return bool(old == new)


def settle_signal_outcomes(db: Session, *, horizons: tuple[int, ...] = HORIZONS) -> dict[str, Any]:
    """把 signal_log 中全部信号按 horizons 结算并 upsert 到 signal_outcomes（幂等）。"""
    signals = db.query(SignalLog).order_by(SignalLog.id).all()
    closes_by_ts = _load_closes(db, {str(s.ts_code) for s in signals})
    existing = {
        (row.signal_id, int(row.horizon_days)): row for row in db.query(SignalOutcome).all()
    }
    inserted = updated = unchanged = 0
    status_counts = {"settled": 0, "pending": 0, "no_data": 0}
    for signal in signals:
        closes = closes_by_ts.get(str(signal.ts_code), [])
        for horizon in horizons:
            computed = compute_outcome(signal, closes, int(horizon))
            status = str(computed["status"])
            status_counts[status] = status_counts.get(status, 0) + 1
            row = existing.get((computed["signal_id"], int(horizon)))
            if row is None:
                db.add(SignalOutcome(**computed))
                inserted += 1
                continue
            changed = any(
                not _same_value(field, getattr(row, field), computed[field])
                for field in _MUTABLE_FIELDS
            )
            if changed:
                for field in _MUTABLE_FIELDS:
                    setattr(row, field, computed[field])
                updated += 1
            else:
                unchanged += 1
    db.commit()
    return {
        "signals": len(signals),
        "horizons": list(horizons),
        "rows_inserted": inserted,
        "rows_updated": updated,
        "rows_unchanged": unchanged,
        "status_counts": status_counts,
    }


def _median(sorted_values: list[float]) -> float:
    n = len(sorted_values)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2 == 1:
        return sorted_values[mid]
    return (sorted_values[mid - 1] + sorted_values[mid]) / 2.0


def summarize_outcomes(
    db: Session,
    *,
    horizon: int = 1,
    strategy: str | None = None,
    min_samples: int = 10,
) -> dict[str, Any]:
    """按 strategy × confidence 分档汇总已结算胜率与调整后收益（标 n 与 low_sample）。"""
    if horizon not in HORIZONS:
        raise ValueError(f"horizon 仅支持 {HORIZONS}")
    query = db.query(SignalOutcome).filter(SignalOutcome.horizon_days == horizon)
    if strategy:
        query = query.filter(SignalOutcome.strategy_name == strategy.strip())
    rows = query.all()
    status_counts = {"settled": 0, "pending": 0, "no_data": 0}
    grouped: dict[tuple[str, str, str], list[SignalOutcome]] = defaultdict(list)
    for row in rows:
        status = str(row.status or "")
        status_counts[status] = status_counts.get(status, 0) + 1
        if status != "settled":
            continue
        conf = float(row.confidence) if row.confidence is not None else None
        key = (str(row.strategy_name), str(row.strategy_version or ""), confidence_bucket(conf))
        grouped[key].append(row)
    groups: list[dict[str, Any]] = []
    for (strategy_name, strategy_version, bucket), items in sorted(grouped.items()):
        n = len(items)
        wins = sum(1 for item in items if item.is_win)
        returns = sorted(
            float(item.adjusted_return) for item in items if item.adjusted_return is not None
        )
        groups.append(
            {
                "strategy_name": strategy_name,
                "strategy_version": strategy_version,
                "confidence_bucket": bucket,
                "n": n,
                "win_rate": round(wins / n, 4) if n else None,
                "avg_adjusted_return": round(sum(returns) / len(returns), 6) if returns else None,
                "median_adjusted_return": round(_median(returns), 6) if returns else None,
                "low_sample": n < min_samples,
            }
        )
    return {
        "horizon_days": horizon,
        "horizon_label": f"T+{horizon}",
        "definition": OUTCOME_DEFINITION,
        "confidence_note": CONFIDENCE_NOTE,
        "min_samples": min_samples,
        "total": len(rows),
        "settled": status_counts.get("settled", 0),
        "pending": status_counts.get("pending", 0),
        "no_data": status_counts.get("no_data", 0),
        "groups": groups,
    }
