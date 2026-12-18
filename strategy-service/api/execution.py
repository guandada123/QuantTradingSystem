"""
Execution Integration API
Provides endpoints for signal-triggered trading and cross-service operations
"""

import logging

from core.config import settings
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from models.database import get_db_session
from models.enums import StrategyName
from pydantic import BaseModel
from services.execution_client import execution_client

logger = logging.getLogger(__name__)
router = APIRouter(tags=["交易执行"])


class SignalExecuteRequest(BaseModel):
    ts_code: str
    direction: str  # BUY or SELL
    price: float
    quantity: int
    strategy_name: StrategyName | None = None
    account_id: str = "REAL_001"


class AutoTradeConfig(BaseModel):
    enabled: bool
    max_order_amount: float = 50000
    allowed_strategies: list[StrategyName] = []


class CompatOrderSubmitRequest(BaseModel):
    """orders.html 兼容下单请求（转发 execution-service /api/v1/orders/submit）。"""

    account_id: str = "REAL_001"
    ts_code: str
    direction: str  # BUY / SELL
    order_type: str = "LIMIT"
    price: float | None = None
    quantity: int = 100
    trigger_price: float | None = None
    strategy_name: str | None = None


class CompatClosePositionRequest(BaseModel):
    """orders.html 兼容平仓请求（转发 execution-service /api/v1/positions/close）。"""

    account_id: str = "REAL_001"
    ts_code: str
    quantity: int
    price: float


_REJECTED_ORDER_STATUSES = frozenset({"REJECTED", "CANCELLED", "CANCELED", "FAILED", "EXPIRED"})


def _execution_error(result: object) -> str | None:
    """判断下单结果是否失败：失败返回错误文本，明确成功返回 None（fail-closed）。

    execution-service 提交订单返回 {"code": 0, "success": bool, "data": {...}}：
      - data.status == "FILLED" 且 execution.success 不为 False → 成功；
      - data.status == "REJECTED" 或 execution.success is False → 失败（不得当成功）；
      - data 缺失、status 未知 → 失败（fail-closed）。
    legacy 响应（无 code，只有 success=True）仍视为成功，保持旧客户端兼容。
    """
    if not isinstance(result, dict):
        return "execution-service 返回结构异常"
    data = result.get("data") if isinstance(result.get("data"), dict) else None
    execution = data.get("execution") if data and isinstance(data.get("execution"), dict) else None
    exec_error = execution.get("error") if execution else None
    if result.get("success") is False:
        return str(result.get("error") or result.get("message") or exec_error or "下单失败")
    if result.get("code") == 0:
        if not data:
            return "下单响应缺少订单数据"
        execution_success = execution.get("success") if execution else None
        status = str(data.get("status") or "").upper()
        if status in _REJECTED_ORDER_STATUSES:
            return str(exec_error or result.get("message") or f"订单被拒绝(status={status})")
        if execution_success is False:
            return str(
                exec_error or result.get("message") or f"订单未成交(status={status or 'UNKNOWN'})"
            )
        if status == "FILLED":
            return None
        return f"下单响应缺少可确认的成交状态(status={status or 'missing'})"
    if result.get("success") is True:
        return None
    return str(result.get("message") or result.get("error") or "下单响应缺少成功标识")


@router.post("/signal-execute")
async def execute_signal(req: SignalExecuteRequest):
    """Execute a trading signal by submitting order to execution-service"""
    if not settings.AUTO_EXECUTE_SIGNALS:
        return {
            "success": False,
            "mode": "notify_only",
            "message": "自动执行已关闭，仅记录信号。如需自动执行请开启 AUTO_EXECUTE_SIGNALS",
            "signal": req.dict(),
        }

    # Submit to execution service
    result = await execution_client.submit_order(
        account_id=req.account_id,
        ts_code=req.ts_code,
        direction=req.direction,
        order_type="LIMIT",
        price=req.price,
        quantity=req.quantity,
        strategy_name=req.strategy_name,
        source="AUTO",
    )
    error = _execution_error(result)

    # 飞书告警：自动执行结果通知
    try:
        from services.feishu_alert import AlertLevel, AlertType, get_alert_service

        alert = get_alert_service(settings.FEISHU_WEBHOOK)
        if alert and alert.enabled:
            if error is not None:
                # 执行失败告警
                await alert.send_alert(
                    alert_type=AlertType.SYSTEM_ERROR,
                    level=AlertLevel.WARNING,
                    title=f"信号执行失败: {req.ts_code}",
                    content=(
                        f"**股票**: {req.ts_code}\n"
                        f"**方向**: {req.direction}\n"
                        f"**价格**: ¥{req.price:.2f}\n"
                        f"**数量**: {req.quantity}\n"
                        f"**错误**: {error}"
                    ),
                    data={"策略": req.strategy_name or "未指定", "账户": req.account_id},
                )
            else:
                # 自动执行成功告警
                await alert.send_alert(
                    alert_type=AlertType.SIGNAL,
                    level=AlertLevel.INFO,
                    title=f"信号已自动执行: {req.direction} {req.ts_code}",
                    content=(
                        f"**股票**: {req.ts_code}\n"
                        f"**方向**: {req.direction}\n"
                        f"**价格**: ¥{req.price:.2f}\n"
                        f"**数量**: {req.quantity}\n"
                        f"**策略**: {req.strategy_name or '未指定'}\n\n"
                        f"✅ 订单已提交至执行服务"
                    ),
                    data={"账户": req.account_id, "金额": f"¥{req.price * req.quantity:.0f}"},
                )
    except Exception as alert_e:
        logger.warning(f"执行告警推送失败(非致命): {alert_e}")

    if error is not None:
        return {
            "success": False,
            "mode": "auto_execute",
            "message": f"下单失败: {error}",
            "error": error,
            "execution_result": result,
        }
    return {"success": True, "mode": "auto_execute", "execution_result": result}


@router.get("/positions")
async def get_execution_positions(account_id: str = "REAL_001"):
    """Proxy to execution-service positions"""
    return await execution_client.get_positions(account_id)


@router.get("/risk-check/{ts_code}")
async def check_execution_risk(ts_code: str):
    """Proxy risk check to execution-service"""
    return await execution_client.check_risk(ts_code)


@router.get("/config")
async def get_auto_trade_config():
    """Get current auto-trade configuration"""
    return {
        "auto_execute_enabled": settings.AUTO_EXECUTE_SIGNALS,
        "execution_service_url": settings.EXECUTION_SERVICE_URL,
        "status": "connected",
    }


@router.post("/config")
async def update_auto_trade_config(config: AutoTradeConfig):
    """Update auto-trade configuration (runtime only, not persisted)"""
    settings.AUTO_EXECUTE_SIGNALS = config.enabled
    return {"success": True, "auto_execute_enabled": settings.AUTO_EXECUTE_SIGNALS}


# ── orders.html 兼容路由（v1 前缀适配）──


@router.get("/v1/positions/")
async def get_execution_positions_v1(account_id: str = "REAL_001"):
    """Proxy to execution-service positions (v1 compat)"""
    return await execution_client.get_positions(account_id)


@router.get("/v1/positions/summary")
async def get_execution_positions_summary_v1(account_id: str = "REAL_001"):
    """账户资金/持仓摘要（兼容 orders.html）：真实读取 accounts 表，不再伪造 10 万现金。"""
    from repositories import account_repo

    with get_db_session() as db:
        data = account_repo.get_account_summary(db, account_id)
    if not data:
        return {"code": -1, "message": f"账户 {account_id} 不存在", "data": None}
    return {
        "code": 0,
        "data": {
            "total_assets": data["total_assets"],
            "available_cash": data["available_cash"],
            "market_value": data["market_value"],
            # orders.html 的「今日盈亏」字段沿用账户累计盈亏口径（accounts.total_profit_loss）
            "day_pnl": data["total_profit_loss"],
        },
    }


@router.get("/v1/orders/")
async def get_execution_orders_v1(account_id: str = "REAL_001", limit: int = 50, status: str = ""):
    """订单列表（兼容 orders.html v1 路由）"""
    from models.models import Order

    try:
        with get_db_session() as session:
            q = session.query(Order).filter(Order.account_id == account_id)
            if status:
                q = q.filter(Order.status == status)
            records = q.order_by(Order.created_at.desc()).limit(limit).all()
            data = []
            for r in records:
                data.append(
                    {
                        "order_id": r.order_id,
                        "ts_code": r.ts_code,
                        "direction": r.direction,
                        "order_type": r.order_type or "LIMIT",
                        "price": float(r.price) if r.price else None,
                        "quantity": r.quantity,
                        "status": r.status or "PENDING",
                        "created_at": r.created_at.isoformat() if r.created_at else "",
                    }
                )
        return {"code": 0, "data": data}
    except Exception as e:
        logger.warning(f"订单查询失败: {e}")
        return {"code": -1, "message": f"订单查询失败: {e}", "data": []}


@router.post("/v1/orders/submit")
async def post_execution_order_submit_v1(req: CompatOrderSubmitRequest):
    """提交订单兼容端点：转发 execution-service 真实下单（原为返回 MOCK 的假成功桩）。"""
    result = await execution_client.submit_order(
        account_id=req.account_id,
        ts_code=req.ts_code,
        direction=req.direction,
        order_type=req.order_type,
        price=req.price,
        quantity=req.quantity,
        strategy_name=req.strategy_name,
        source="MANUAL",
        trigger_price=req.trigger_price,
    )
    error = _execution_error(result)
    if error is not None:
        return {
            "code": -1,
            "success": False,
            "message": error,
            "data": result.get("data") if isinstance(result, dict) else None,
        }
    return result


@router.post("/v1/orders/{order_id}/cancel")
async def cancel_execution_order_v1(order_id: str):
    """撤单兼容端点：转发 execution-service POST /api/v1/orders/{order_id}/cancel。"""
    return await execution_client.cancel_order(order_id)


@router.post("/v1/positions/close")
async def close_execution_position_v1(req: CompatClosePositionRequest):
    """平仓兼容端点：转发 execution-service POST /api/v1/positions/close。"""
    return await execution_client.close_position(
        ts_code=req.ts_code,
        quantity=req.quantity,
        price=req.price,
        account_id=req.account_id,
    )


@router.get("/health")
async def execution_health():
    """执行服务健康检查：真实探测 execution-service /health；不可达或非 healthy 返回 503。"""
    try:
        status = await execution_client.check_health()
    except Exception as e:
        logger.warning(f"execution-service 健康探测失败: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "execution_service": "unreachable",
                "error": str(e)[:200],
            },
        )
    healthy = isinstance(status, dict) and status.get("status") == "healthy"
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "healthy" if healthy else "degraded",
            "execution_service": status,
        },
    )
