"""交易信号 API 路由（3-1a：改为读信号账本 signal_log，2026-12-19）。

Endpoints:
- GET  /signals/     — 信号账本列表（按代码/方向/策略/最低置信度过滤）
- GET  /signals/{id} — 单条信号详情（含 raw_signal 分析）

数据来源：`signal_log` 表（影子账本，由 live_pipeline 幂等写入）。
表不可读（迁移 005 未执行 / 数据库异常）时返回空列表并显式标出
`ledger.table_ready=false`——**空列表不代表从未有信号**。
"""

import logging

from fastapi import APIRouter, Depends, Query
from models.database import get_db
from pydantic import BaseModel, ConfigDict, Field
from repositories import signal_log_repo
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
