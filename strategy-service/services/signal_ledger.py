"""信号账本构建与写入（3-1a，2026-12-19）。

影子账本，不关联实盘账户（Q3：账户 ↔ 报告 ↔ 持仓快照映射未确认前只做影子账本）。

稳定标识：
  · run_id：优先取 report["run_id"]；否则由 `trade_date|generated_at` UUIDv5 派生
    （同一份报告 JSON 重复导入得到同一 run_id，不同批次天然不同）。
  · idempotency_key：sha256(`trade_date|ts_code|strategy_name|strategy_version|direction`)，
    同一交易日/标的/策略/版本/方向只记一条（重复运行不新增）。
  · signal_id：UUIDv5(idempotency_key)，稳定可复现。

confidence 定义（如实记录，不粉饰）：
  · live_pipeline 的 `combo_confidence = |combo.signal|`，`combo.signal ∈ {-1, 0, 1}`，
    因此可交易 BUY/SELL 信号的 confidence 恒为 1.0（二值），**不是校准概率**，
    不能单独作为置信度分档依据（3-1b 需另行定义并标注样本量 n）。

只记录可交易信号（`report["buy"]` / `report["sell"]`）；HOLD 不是信号不入账。
旧版报告（无 `as_of` / `signal_status` / `executable`）仍可写入：
`signal_status="unknown"`、`executable=None`、`input_asof=None`。
历史 12 份旧 JSON 未自动回填——旧报告缺少行情源 `as_of`（仅有本地上传时间
`generated_at`），回填前须先确定 as_of 口径；空账本不得解读为「从未有信号」。
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import uuid
from datetime import date, datetime
from typing import Any

from services.backtest_semantics import ENGINE_SEMANTICS_VERSION

logger = logging.getLogger(__name__)

STRATEGY_NAME = "combo-vwm-bbr"
STRATEGY_VERSION = ENGINE_SEMANTICS_VERSION
CONFIDENCE_DEFINITION = (
    "combo_confidence = |combo.signal|，combo.signal ∈ {-1,0,1} → BUY/SELL 恒为 1.0（二值），"
    "非校准概率；不可单独作为置信度分档依据（3-1b 需另行定义并标注样本量 n）"
)
_ACTIONABLE = ("BUY", "SELL")
_RUN_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "qts.signal-ledger.run")
_SIGNAL_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "qts.signal-ledger.signal")
_CRED_RE = re.compile(r"://[^@\s/]+@")


def _sanitize(text: object) -> str:
    return _CRED_RE.sub("://***@", str(text))


def _coerce_trade_date(value: Any) -> date | None:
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


def compute_run_id(report: dict[str, Any]) -> str:
    """一次报告批次的稳定标识。"""
    explicit = report.get("run_id")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    trade_date = str(report.get("trade_date") or "").strip()
    generated_at = str(report.get("generated_at") or "").strip()
    if trade_date or generated_at:
        basis = f"{trade_date}|{generated_at}"
    else:
        basis = json.dumps(report, sort_keys=True, ensure_ascii=False, default=str)
    return uuid.uuid5(_RUN_NAMESPACE, basis).hex


def compute_idempotency_key(
    trade_date: date | str,
    ts_code: str,
    strategy_name: str,
    strategy_version: str,
    direction: str,
) -> str:
    td = trade_date.isoformat() if isinstance(trade_date, date) else str(trade_date).strip()
    basis = "|".join(
        [
            td,
            ts_code.strip().upper(),
            strategy_name.strip(),
            str(strategy_version).strip(),
            direction.strip().upper(),
        ]
    )
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _confidence(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_input_asof(entry: dict[str, Any]) -> datetime | None:
    raw = entry.get("as_of")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo is not None else parsed


def build_signal_record(
    entry: dict[str, Any], report: dict[str, Any], *, default_direction: str | None = None
) -> dict[str, Any]:
    """把 report 中的一条信号条目转为 signal_log 记录（dict）。"""
    trade_date = _coerce_trade_date(report.get("trade_date") or report.get("generated_at"))
    if trade_date is None:
        raise ValueError("report 缺少可解析的 trade_date / generated_at")
    ts_code = str(entry.get("ts_code") or "").strip().upper()
    if not ts_code:
        raise ValueError("entry 缺少 ts_code")
    direction = (
        str(entry.get("combo_signal") or entry.get("direction") or default_direction or "")
        .strip()
        .upper()
    )
    if direction not in _ACTIONABLE:
        raise ValueError(f"仅记录可交易 BUY/SELL 信号，收到 {direction!r}")

    key = compute_idempotency_key(trade_date, ts_code, STRATEGY_NAME, STRATEGY_VERSION, direction)
    raw: dict[str, Any] = copy.deepcopy(entry)
    realtime_raw = raw.get("realtime")
    realtime: dict[str, Any] = realtime_raw if isinstance(realtime_raw, dict) else {}
    quote_source = "tencent" if realtime.get("current_price") is not None else "unknown"
    executable_raw = entry.get("executable")
    executable = executable_raw if isinstance(executable_raw, bool) else None
    signal_status_raw = entry.get("signal_status")
    signal_status = (
        signal_status_raw if isinstance(signal_status_raw, str) and signal_status_raw else "unknown"
    )
    return {
        "signal_id": uuid.uuid5(_SIGNAL_NAMESPACE, key),
        "run_id": compute_run_id(report),
        "idempotency_key": key,
        "trade_date": trade_date,
        "ts_code": ts_code,
        "name": str(entry.get("name") or ""),
        "strategy_name": STRATEGY_NAME,
        "strategy_version": STRATEGY_VERSION,
        "direction": direction,
        "confidence": _confidence(entry.get("combo_confidence")),
        "confidence_definition": CONFIDENCE_DEFINITION,
        "raw_signal": raw,
        "signal_status": signal_status,
        "executable": executable,
        "input_asof": _parse_input_asof(entry),
        "quote_source": quote_source,
        "source": str(entry.get("source") or "") or None,
    }


def collect_signal_records(report: dict[str, Any]) -> list[dict[str, Any]]:
    """抽取 report 中所有可交易信号（buy + sell）并转为账本记录。"""
    records: list[dict[str, Any]] = []
    for section, default_direction in (("buy", "BUY"), ("sell", "SELL")):
        entries = report.get(section)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            records.append(build_signal_record(entry, report, default_direction=default_direction))
    return records


def persist_report_signals(report: dict[str, Any], *, db: Any = None) -> dict[str, Any]:
    """把 report 中的可交易信号幂等写入 signal_log。

    失败不抛出（返回 status=error），由调用方决定是否告警——live_pipeline 的报告文件
    与退出码契约不受账本写入影响。db 可注入（测试用），缺省走 get_db_session()。
    """
    run_id = compute_run_id(report)
    try:
        records = collect_signal_records(report)
    except ValueError as exc:
        logger.warning("信号账本记录构建失败: %s", exc)
        return {
            "status": "error",
            "run_id": run_id,
            "candidates": 0,
            "inserted": 0,
            "skipped": 0,
            "error": str(exc),
        }
    if not records:
        return {"status": "ok", "run_id": run_id, "candidates": 0, "inserted": 0, "skipped": 0}
    try:
        from repositories.signal_log_repo import insert_records

        if db is not None:
            inserted, skipped = insert_records(db, records)
        else:
            from models.database import get_db_session

            with get_db_session() as session:
                inserted, skipped = insert_records(session, records)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "信号账本写入失败（不影响报告输出）: %s: %s",
            type(exc).__name__,
            _sanitize(exc)[:200],
        )
        return {
            "status": "error",
            "run_id": run_id,
            "candidates": len(records),
            "inserted": 0,
            "skipped": 0,
            "error": f"{type(exc).__name__}: {_sanitize(exc)[:200]}",
        }
    return {
        "status": "ok",
        "run_id": run_id,
        "candidates": len(records),
        "inserted": inserted,
        "skipped": skipped,
    }
