"""
AI调度器微服务 v1.0
负责智能选股扫描、AI每日复盘等AI任务的调度与管理
独立微服务，端口8002
"""

import os
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from services.feishu_alert import AlertLevel, HealthAlertService
from services.health_monitor import HealthMonitor

from shared.logging_config import configure_logging, get_logger
from shared.middleware import TraceIDMiddleware, setup_trace_logging

configure_logging("ai-scheduler")
setup_trace_logging()
logger = get_logger(__name__)

# Prometheus metrics
ai_calls_total = Counter("ai_calls_total", "Total number of AI API calls", ["model"])
ai_latency_seconds = Histogram("ai_latency_seconds", "AI call latency in seconds", ["model"])
scheduled_tasks_active = Gauge(
    "scheduled_tasks_active", "Number of currently active scheduled tasks"
)
# WebSocket 指标
websocket_connections_active = Gauge(
    "websocket_connections_active", "Active WebSocket connections", ["service"]
)

http_requests_total = Counter(
    "http_requests_total", "Total HTTP requests", ["method", "endpoint", "status"]
)
http_request_duration_seconds = Histogram(
    "http_request_duration_seconds", "HTTP request duration in seconds", ["method", "endpoint"]
)


# 全局健康监控实例
health_monitor: HealthMonitor | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期"""
    global health_monitor
    logger.info("🤖 AI调度器启动中...")
    logger.info(f"  策略服务: {settings.STRATEGY_SERVICE_URL}")
    logger.info(f"  执行服务: {settings.EXECUTION_SERVICE_URL}")

    # 初始化飞书告警和健康监控
    alert_service = None
    if settings.FEISHU_WEBHOOK:
        alert_service = HealthAlertService(settings.FEISHU_WEBHOOK)
        logger.info("  飞书告警服务已启用")
    else:
        logger.warning("  FEISHU_WEBHOOK 未配置，告警功能禁用")

    health_monitor = HealthMonitor(alert_service=alert_service)
    await health_monitor.start(interval=settings.HEALTH_CHECK_INTERVAL)

    # 初始化任务调度器（与 api/schedule.py 共享 _tasks 引用）
    import api.schedule as sched_module

    init_scheduler(task_store=sched_module._tasks)
    logger.info("  ✅ 任务调度器已初始化（scan/review 将异步执行）")

    yield

    # 关闭健康监控
    if health_monitor:
        await health_monitor.stop()
    logger.info("AI调度器关闭中...")


from core.config import settings

app = FastAPI(
    title="QuantTradingSystem - AI调度器",
    description="A股量化交易系统 - AI智能调度微服务",
    version="1.0.0",
    lifespan=lifespan,
    dependencies=[],  # auth handled per-route
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)

# Trace ID 中间件 — 跨服务请求链路追踪
app.add_middleware(TraceIDMiddleware)

# 响应体脱敏中间件 — 自动脱敏 API Key / Token / Secret 等敏感字段
from shared.middleware import ResponseSanitizerMiddleware

app.add_middleware(ResponseSanitizerMiddleware)

# 限流中间件
from shared.rate_limiter import RateLimitMiddleware

app.add_middleware(RateLimitMiddleware, max_requests=60, window_seconds=60)

# WebSocket 连接管理器 — 挂载指标回调
from api.ws_scheduler import ws_manager as sched_ws_manager

sched_ws_manager._on_count_change = lambda n: websocket_connections_active.labels(
    service="ai-scheduler"
).set(n)

# 注册路由
from api.schedule import init_scheduler
from api.schedule import router as schedule_router
from api.ws_scheduler import router as ws_router

app.include_router(schedule_router, prefix="/api/v1/scheduler", tags=["调度任务"])
app.include_router(ws_router, prefix="/ws", tags=["WebSocket实时推送"])


@app.get("/", dependencies=[])
async def root():
    return {"service": "QuantTradingSystem AI Scheduler", "version": "1.0.0", "status": "running"}


@app.get("/health", dependencies=[])
async def health():
    return {"status": "healthy", "service": "ai-scheduler"}


@app.get("/metrics", dependencies=[])
async def metrics():
    return Response(content=generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/v1/health-monitor/status", dependencies=[])
async def health_monitor_status():
    """获取各服务健康状态"""
    if health_monitor is None:
        return {"error": "健康监控未初始化", "services": {}}
    status = health_monitor.get_status()
    return {
        "services": status,
        "all_healthy": all(status.values()) if status else False,
    }


@app.post("/api/v1/health-monitor/test-alert", dependencies=[])
async def health_monitor_test_alert():
    """发送一条测试告警到飞书群"""
    if health_monitor is None or health_monitor.alert_service is None:
        raise HTTPException(status_code=503, detail="飞书告警服务未配置（FEISHU_WEBHOOK 未设置）")
    try:
        sent = await health_monitor.alert_service.send_alert(
            title="🧪 测试告警",
            content="这是一条来自量化交易系统 AI 调度器的测试消息。\n\n如果你收到这条消息，说明飞书告警通道工作正常！",
            level=AlertLevel.INFO,
        )
        if sent is False:
            raise HTTPException(
                status_code=502,
                detail="飞书测试告警发送失败（业务码校验未通过或被限流）",
            )
        return {"success": True, "message": "测试告警已发送到飞书群"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"测试告警发送失败: {e}")
        raise HTTPException(status_code=500, detail=f"发送失败: {str(e)}") from e


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    duration = time.time() - start_time
    if request.url.path not in ("/metrics", "/health"):
        http_requests_total.labels(
            method=request.method, endpoint=request.url.path, status=str(response.status_code)
        ).inc()
        http_request_duration_seconds.labels(
            method=request.method, endpoint=request.url.path
        ).observe(duration)
    return response


if __name__ == "__main__":
    uvicorn.run("main:app", host=settings.SERVICE_HOST, port=settings.SERVICE_PORT, reload=False)
