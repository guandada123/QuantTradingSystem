"""点时证据账本写入（5-1，2026-12-19）。

与信号账本共享稳定 `signal_id`（逻辑引用、不建外键），但语义独立：记录的是
**信号所依据的输入证据快照**（原文样本、来源、可回源定位、信息可得时间点）。

point-in-time 规则（不冒充精确时点）：
- 输入带 `as_of`（行情源时间戳）→ `point_in_time=as_of`、`pit_status="exact"`；
- 缺 `as_of` → 回退报告 `generated_at`（本地产出时间，不是源时间）、`pit_status="derived_fallback"`；
- 两者都缺 → `point_in_time=None`、`pit_status="missing"`。

原文样本 `raw_sample` = 该条信号条目规范化 JSON（sort_keys），`content_hash=sha256(raw_sample)`
可回源核对；幂等键 `dedupe_key=sha256(signal_id|evidence_type)`，`evidence_id=UUIDv5(dedupe_key)`。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import date, datetime
from typing import Any

from services import signal_ledger

logger = logging.getLogger(__name__)

EVIDENCE_TYPE_LIVE_SIGNAL_INPUT = "live_signal_input"
_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "qts.evidence-ledger")
_CRED_RE = re.compile(r"://[^@\s/]+@")


def _sanitize(text: object) -> str:
    return _CRED_RE.sub("://***@", str(text))


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        if len(raw) >= 10 and raw[4] == "-":
            return date.fromisoformat(raw[:10])
        return datetime.strptime(raw, "%Y%m%d").date()
    except ValueError:
        try:
            return datetime.fromisoformat(raw).date()
        except ValueError:
            return None


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def build_evidence_record(
    entry: dict[str, Any], report: dict[str, Any], signal_id: Any
) -> dict[str, Any]:
    """把一条信号条目转为 evidence_log 记录（dict）。"""
    signal_uid = uuid.UUID(str(signal_id))
    evidence_type = EVIDENCE_TYPE_LIVE_SIGNAL_INPUT
    dedupe_key = hashlib.sha256(f"{signal_uid}|{evidence_type}".encode()).hexdigest()
    evidence_id = uuid.uuid5(_NAMESPACE, dedupe_key)
    trade_date = _parse_date(report.get("trade_date") or report.get("generated_at"))
    ts_code = str(entry.get("ts_code") or "").strip().upper()
    direction = str(entry.get("combo_signal") or entry.get("direction") or "").strip().upper()
    run_id = signal_ledger.compute_run_id(report)

    point_in_time = _parse_dt(entry.get("as_of"))
    if point_in_time is not None:
        pit_status = "exact"
    else:
        point_in_time = _parse_dt(report.get("generated_at"))
        pit_status = "derived_fallback" if point_in_time is not None else "missing"

    raw_sample = json.dumps(entry, ensure_ascii=False, sort_keys=True, default=str)
    content_hash = hashlib.sha256(raw_sample.encode("utf-8")).hexdigest()
    realtime_raw = entry.get("realtime")
    realtime: dict[str, Any] = realtime_raw if isinstance(realtime_raw, dict) else {}
    source = (
        "tencent_quote" if realtime.get("current_price") is not None else "live_pipeline_fallback"
    )
    claim = (
        f"{signal_ledger.STRATEGY_NAME} {direction} {ts_code} on {trade_date} "
        f"(pit_status={pit_status})"
    )
    return {
        "evidence_id": evidence_id,
        "dedupe_key": dedupe_key,
        "signal_id": signal_uid,
        "run_id": run_id,
        "trade_date": trade_date,
        "ts_code": ts_code,
        "evidence_type": evidence_type,
        "claim": claim,
        "source": source,
        "source_ref": f"live_signals:{run_id}:{ts_code}:{direction}",
        "point_in_time": point_in_time,
        "pit_status": pit_status,
        "raw_sample": raw_sample,
        "content_hash": content_hash,
    }


def collect_report_evidence(report: dict[str, Any]) -> list[dict[str, Any]]:
    """从 live_pipeline 报告抽取可交易信号的输入证据记录。"""
    records = signal_ledger.collect_signal_records(report)
    return [build_evidence_record(rec["raw_signal"], report, rec["signal_id"]) for rec in records]


def persist_report_evidence(report: dict[str, Any], *, db: Any = None) -> dict[str, Any]:
    """把报告的证据快照幂等写入 evidence_log；失败 fail-soft 返回 status=error。"""
    try:
        records = collect_report_evidence(report)
    except ValueError as exc:
        logger.warning("证据账本记录构建失败: %s", exc)
        return {"status": "error", "candidates": 0, "inserted": 0, "skipped": 0, "error": str(exc)}
    if not records:
        return {"status": "ok", "candidates": 0, "inserted": 0, "skipped": 0}
    try:
        from repositories.evidence_repo import insert_records

        if db is not None:
            inserted, skipped = insert_records(db, records)
        else:
            from models.database import get_db_session

            with get_db_session() as session:
                inserted, skipped = insert_records(session, records)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "证据账本写入失败（不影响报告输出）: %s: %s", type(exc).__name__, _sanitize(exc)[:200]
        )
        return {
            "status": "error",
            "candidates": len(records),
            "inserted": 0,
            "skipped": 0,
            "error": f"{type(exc).__name__}: {_sanitize(exc)[:200]}",
        }
    return {"status": "ok", "candidates": len(records), "inserted": inserted, "skipped": skipped}
