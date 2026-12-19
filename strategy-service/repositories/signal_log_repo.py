"""数据仓库层 - 信号账本（signal_log，3-1a，2026-12-19）

只增不改的影子账本读写：幂等写入（按 idempotency_key 去重）、按条件查询列表与详情。
不对 stock_pool 建外键，不关联实盘账户（Q3 未确认账户映射前仅作影子账本）。
"""

from __future__ import annotations

import uuid
from typing import Any

from models.models import SignalLog
from sqlalchemy import desc
from sqlalchemy.orm import Session

from shared.structured_log import get_logger

logger = get_logger(__name__)


def _to_dict(row: SignalLog) -> dict[str, Any]:
    raw_obj = row.raw_signal
    raw: dict[str, Any] = raw_obj if isinstance(raw_obj, dict) else {}
    realtime_raw = raw.get("realtime")
    realtime: dict[str, Any] = realtime_raw if isinstance(realtime_raw, dict) else {}
    try:
        price = float(realtime.get("current_price") or 0.0)
    except (TypeError, ValueError):
        price = 0.0
    return {
        "signal_id": str(row.signal_id),
        "run_id": row.run_id,
        "ts_code": row.ts_code,
        "name": row.name or "",
        "signal_type": row.direction,
        "direction": row.direction,
        "strategy_name": row.strategy_name,
        "strategy_version": row.strategy_version,
        "confidence": float(row.confidence) if row.confidence is not None else 0.0,
        "confidence_definition": row.confidence_definition,
        "price": price,
        "trade_date": row.trade_date.isoformat() if row.trade_date else None,
        "as_of": row.input_asof.isoformat() if row.input_asof else None,
        "signal_status": row.signal_status,
        "executable": row.executable,
        "quote_source": row.quote_source,
        "source": row.source,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "raw_signal": raw,
    }


def insert_records(db: Session, records: list[dict[str, Any]]) -> tuple[int, int]:
    """幂等写入信号记录，返回 (inserted, skipped)。"""
    inserted = skipped = 0
    for record in records:
        exists = (
            db.query(SignalLog.id)
            .filter(SignalLog.idempotency_key == record["idempotency_key"])
            .first()
        )
        if exists:
            skipped += 1
            continue
        db.add(SignalLog(**record))
        inserted += 1
    db.commit()
    return inserted, skipped


def list_signals(
    db: Session,
    *,
    ts_code: str | None = None,
    signal_type: str | None = None,
    min_confidence: float | None = None,
    strategy: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """按条件查询信号账本，返回 (items, total)。"""
    query = db.query(SignalLog)
    if ts_code:
        query = query.filter(SignalLog.ts_code == ts_code.strip().upper())
    if signal_type:
        query = query.filter(SignalLog.direction == signal_type.strip().upper())
    if strategy:
        query = query.filter(SignalLog.strategy_name == strategy.strip())
    if min_confidence is not None:
        # SQLAlchemy 2.1 stubs 把 Column 的 >= 推断为 bool（2.0 为 ColumnElement）；按 Any 传给 filter
        confidence_col: Any = SignalLog.confidence
        query = query.filter(confidence_col >= min_confidence)
    total = int(query.count())
    rows = (
        query.order_by(desc(SignalLog.trade_date), desc(SignalLog.id))
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [_to_dict(r) for r in rows], total


def get_by_signal_id(db: Session, signal_id: str) -> dict[str, Any] | None:
    """按 signal_id（UUID 字符串）读取单条；非法 UUID 返回 None。"""
    try:
        uid = uuid.UUID(str(signal_id))
    except (ValueError, AttributeError):
        return None
    row = db.query(SignalLog).filter(SignalLog.signal_id == uid).first()
    return _to_dict(row) if row else None
