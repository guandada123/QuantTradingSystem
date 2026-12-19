"""数据仓库层 - 点时证据账本（evidence_log，5-1，2026-12-19）只增不改读写封装。"""

from __future__ import annotations

import json
import uuid
from typing import Any

from models.models import EvidenceRecord
from sqlalchemy import desc
from sqlalchemy.orm import Session


def _to_dict(row: EvidenceRecord) -> dict[str, Any]:
    raw_text = str(row.raw_sample or "")
    raw: Any = raw_text
    try:
        raw = json.loads(raw_text) if raw_text else None
    except (TypeError, ValueError):
        raw = raw_text
    return {
        "evidence_id": str(row.evidence_id),
        "signal_id": str(row.signal_id) if row.signal_id else None,
        "run_id": row.run_id,
        "trade_date": row.trade_date.isoformat() if row.trade_date else None,
        "ts_code": row.ts_code,
        "evidence_type": row.evidence_type,
        "claim": row.claim,
        "source": row.source,
        "source_ref": row.source_ref,
        "point_in_time": row.point_in_time.isoformat() if row.point_in_time else None,
        "pit_status": row.pit_status,
        "captured_at": row.captured_at.isoformat() if row.captured_at else None,
        "raw_sample": raw,
        "content_hash": row.content_hash,
    }


def insert_records(db: Session, records: list[dict[str, Any]]) -> tuple[int, int]:
    """幂等写入证据记录（按 dedupe_key 去重），返回 (inserted, skipped)。"""
    inserted = skipped = 0
    for record in records:
        exists = (
            db.query(EvidenceRecord.id)
            .filter(EvidenceRecord.dedupe_key == record["dedupe_key"])
            .first()
        )
        if exists:
            skipped += 1
            continue
        db.add(EvidenceRecord(**record))
        inserted += 1
    db.commit()
    return inserted, skipped


def list_evidence(
    db: Session,
    *,
    ts_code: str | None = None,
    signal_id: str | None = None,
    evidence_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    query = db.query(EvidenceRecord)
    if ts_code:
        query = query.filter(EvidenceRecord.ts_code == ts_code.strip().upper())
    if signal_id:
        try:
            signal_uid = uuid.UUID(str(signal_id))
        except (ValueError, AttributeError):
            return [], 0
        query = query.filter(EvidenceRecord.signal_id == signal_uid)
    if evidence_type:
        query = query.filter(EvidenceRecord.evidence_type == evidence_type.strip())
    total = int(query.count())
    rows = (
        query.order_by(desc(EvidenceRecord.trade_date), desc(EvidenceRecord.id))
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [_to_dict(r) for r in rows], total


def get_by_evidence_id(db: Session, evidence_id: str) -> dict[str, Any] | None:
    try:
        uid = uuid.UUID(str(evidence_id))
    except (ValueError, AttributeError):
        return None
    row = db.query(EvidenceRecord).filter(EvidenceRecord.evidence_id == uid).first()
    return _to_dict(row) if row else None
