"""交易信号 API 路由（3-1a：改为读信号账本 signal_log，2026-12-19）。

Endpoints:
- GET  /signals/     — 信号账本列表（按代码/方向/策略/最低置信度过滤）
- GET  /signals/{id} — 单条信号详情（含 raw_signal 分析）

数据来源：`signal_log` 表（影子账本，由 live_pipeline 幂等写入）。
表不可读（迁移 005 未执行 / 数据库异常）时返回空列表并显式标出
`ledger.table_ready=false`——**空列表不代表从未有信号**。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from models.database import get_db
from pydantic import BaseModel, ConfigDict, Field
from repositories import evidence_repo, signal_log_repo
from services.signal_outcomes import summarize_outcomes
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Signals"])


class SignalItem(BaseModel):
    """交易信号条目"""

    signal_id: str = Field(..., json_schema_extra={"example": "SIG_001"})
    ts_code: str = Field(..., json_schema_extra={"example": "000001.SZ"}, description="证券代码")
    name: str = Field("", json_schema_extra={"example": "平安银行"})
    signal_type: str = Field(
        ...,
        json_schema_extra={"example": "golden_cross"},
        description="信号类型: golden_cross, macd_divergence, volume_breakout",
    )
    direction: str = Field("BUY", json_schema_extra={"example": "BUY"}, description="BUY / SELL")
    confidence: float = Field(..., ge=0, le=1, json_schema_extra={"example": 0.85})
    price: float = Field(..., json_schema_extra={"example": 12.50})
    created_at: str = Field(..., json_schema_extra={"example": "2026-06-11T14:30:00"})

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "signal_id": "SIG_001",
                "ts_code": "000001.SZ",
                "name": "平安银行",
                "signal_type": "golden_cross",
                "direction": "BUY",
                "confidence": 0.85,
                "price": 12.50,
                "created_at": "2026-06-11T14:30:00",
            }
        }
    )


def _ledger_unavailable(exc: Exception) -> dict:
    return {
        "table_ready": False,
        "error_type": type(exc).__name__,
        "note": "signal_log 账本不可读（迁移 005 未执行或数据库异常）；空列表不代表从未有信号",
    }


@router.get(
    "/",
    response_model=dict,
    summary="获取交易信号列表",
    description=(
        "从信号账本 signal_log 读取交易信号，可按股票代码、方向、策略和最低置信度筛选。"
        "confidence 为策略原始值（combo_confidence = |combo.signal|，可交易信号恒为 1.0），"
        "不是校准概率；详细定义见每条记录的 confidence_definition。"
    ),
)
async def get_signals(
    ts_code: str | None = Query(None, description="证券代码（可选）"),
    signal_type: str | None = Query(None, description="信号方向（可选）：BUY / SELL"),
    min_confidence: float = Query(0.5, ge=0, le=1, description="最低置信度阈值"),
    strategy: str | None = Query(None, description="策略名（可选，默认 combo-vwm-bbr）"),
    limit: int = Query(50, ge=1, le=200, description="返回数量上限"),
    db: Session = Depends(get_db),
):
    """Get trading signals from the signal ledger."""
    filters = {
        "ts_code": ts_code,
        "signal_type": signal_type,
        "strategy": strategy,
        "min_confidence": min_confidence,
    }
    active_filters = {k: v for k, v in filters.items() if v}
    try:
        signals, total = signal_log_repo.list_signals(
            db,
            ts_code=ts_code,
            signal_type=signal_type,
            strategy=strategy,
            min_confidence=min_confidence,
            limit=limit,
        )
    except SQLAlchemyError as exc:
        logger.warning("信号账本查询失败: %s", type(exc).__name__)
        return {
            "code": 0,
            "data": {
                "signals": [],
                "total": 0,
                "filters": active_filters,
                "ledger": _ledger_unavailable(exc),
            },
        }
    return {
        "code": 0,
        "data": {
            "signals": signals,
            "total": total,
            "filters": active_filters,
            "ledger": {"table_ready": True},
        },
    }


@router.get(
    "/evidence",
    response_model=dict,
    summary="获取点时证据账本列表",
    description=(
        "读取 evidence_log（5-1）：信号所依据的输入证据快照（原文样本可回源、point_in_time 信息可得时间、"
        "pit_status=exact/derived_fallback/missing）。可按 ts_code / signal_id / evidence_type 过滤。"
    ),
)
async def get_signal_evidence_list(
    ts_code: str | None = Query(None, description="证券代码（可选）"),
    signal_id: str | None = Query(None, description="关联信号 signal_id（UUID，可选）"),
    evidence_type: str | None = Query(None, description="证据类型（可选）"),
    limit: int = Query(50, ge=1, le=200, description="返回数量上限"),
    db: Session = Depends(get_db),
):
    """点时证据账本列表。"""
    filters = {"ts_code": ts_code, "signal_id": signal_id, "evidence_type": evidence_type}
    active_filters = {k: v for k, v in filters.items() if v}
    try:
        items, total = evidence_repo.list_evidence(
            db,
            ts_code=ts_code,
            signal_id=signal_id,
            evidence_type=evidence_type,
            limit=limit,
        )
    except SQLAlchemyError as exc:
        logger.warning("证据账本查询失败: %s", type(exc).__name__)
        return {
            "code": 0,
            "data": {
                "evidence": [],
                "total": 0,
                "filters": active_filters,
                "ledger": _ledger_unavailable(exc),
            },
        }
    return {
        "code": 0,
        "data": {
            "evidence": items,
            "total": total,
            "filters": active_filters,
            "ledger": {"table_ready": True},
        },
    }


@router.get(
    "/evidence/{evidence_id}",
    response_model=dict,
    summary="获取单条点时证据详情",
    description="按 evidence_id（UUID）读取证据记录、原文样本（raw_sample）与 content_hash 校验值。",
)
async def get_signal_evidence_detail(evidence_id: str, db: Session = Depends(get_db)):
    """单条点时证据详情。"""
    try:
        item = evidence_repo.get_by_evidence_id(db, evidence_id)
    except SQLAlchemyError as exc:
        logger.warning("证据账本详情查询失败: %s", type(exc).__name__)
        return {
            "code": 0,
            "data": {
                "evidence_id": evidence_id,
                "found": False,
                "ledger": _ledger_unavailable(exc),
            },
        }
    if not item:
        return {
            "code": 0,
            "data": {"evidence_id": evidence_id, "found": False, "ledger": {"table_ready": True}},
        }
    return {
        "code": 0,
        "data": {**item, "found": True, "ledger": {"table_ready": True}},
    }


@router.get(
    "/outcomes",
    response_model=dict,
    summary="获取信号胜率对账（T+1/T+3/T+5）",
    description=(
        "按 strategy × confidence 分档汇总 signal_log 在 T+N 的胜率与调整后收益。"
        "结算口径：信号日收盘价为基准、信号日后第 N 个交易日收盘价结算；"
        "样本量不足（n<min_samples）标 low_sample=true；当前 confidence 为二值，分档无区分度。"
    ),
)
async def get_signal_outcomes(
    horizon: int = Query(1, description="结算周期（交易日）：1 / 3 / 5"),
    strategy: str | None = Query(None, description="策略名（可选）"),
    min_samples: int = Query(10, ge=1, le=10000, description="低于该样本量标记 low_sample"),
    db: Session = Depends(get_db),
):
    """信号胜率对账汇总。"""
    if horizon not in (1, 3, 5):
        raise HTTPException(status_code=422, detail="horizon 仅支持 1 / 3 / 5")
    try:
        data = summarize_outcomes(db, horizon=horizon, strategy=strategy, min_samples=min_samples)
    except SQLAlchemyError as exc:
        logger.warning("信号胜率对账查询失败: %s", type(exc).__name__)
        return {
            "code": 0,
            "data": {
                "horizon_days": horizon,
                "groups": [],
                "ledger": _ledger_unavailable(exc),
            },
        }
    return {"code": 0, "data": data}


@router.get(
    "/{signal_id}",
    response_model=dict,
    summary="获取信号详情",
    description="按 signal_id（UUID）读取信号账本单条记录及其原始信号分析（raw_signal）。",
)
async def get_signal_detail(signal_id: str, db: Session = Depends(get_db)):
    """Get detailed signal analysis from the signal ledger."""
    try:
        item = signal_log_repo.get_by_signal_id(db, signal_id)
    except SQLAlchemyError as exc:
        logger.warning("信号账本详情查询失败: %s", type(exc).__name__)
        return {
            "code": 0,
            "data": {
                "signal_id": signal_id,
                "analysis": {},
                "confidence": 0.0,
                "found": False,
                "ledger": _ledger_unavailable(exc),
            },
        }
    if not item:
        return {
            "code": 0,
            "data": {
                "signal_id": signal_id,
                "analysis": {},
                "confidence": 0.0,
                "found": False,
                "ledger": {"table_ready": True},
            },
        }
    return {
        "code": 0,
        "data": {
            **item,
            "analysis": item.get("raw_signal", {}),
            "confidence": item.get("confidence", 0.0),
            "found": True,
            "ledger": {"table_ready": True},
        },
    }
