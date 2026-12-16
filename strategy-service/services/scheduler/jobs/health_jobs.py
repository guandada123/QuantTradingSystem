"""定时任务 — 系统健康检查。"""

import os
import time

from shared.structured_log import get_logger

logger = get_logger("services.scheduler.jobs")


async def health_check():
    """系统健康检查：检查各服务端点"""
    t0 = time.monotonic()
    logger.info("[定时任务] 系统健康检查")
    try:
        import aiohttp

        from shared.middleware import get_trace_headers

        # execution 不在本容器内：localhost:8001 在 strategy 容器里没有监听者，
        # 探测必然失败 → 健康检查长期误报 execution=DOWN（实证 08-31 起连续 23 次）。
        # 容器内组网要用 compose 服务名，与 EXECUTION_SERVICE_URL 保持一致。
        execution_base = os.getenv("EXECUTION_SERVICE_URL", "http://execution-service:8001")
        services = {
            "strategy": os.getenv("STRATEGY_SERVICE_URL", "http://localhost:8000") + "/health",
            "execution": execution_base.rstrip("/") + "/health",
        }

        statuses = {}
        async with aiohttp.ClientSession(headers=get_trace_headers()) as session:
            for name, url in services.items():
                try:
                    async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                        statuses[name] = "UP" if resp.status == 200 else f"DOWN({resp.status})"
                except Exception:
                    statuses[name] = "DOWN"

        up_count = sum(1 for v in statuses.values() if v == "UP")
        total = len(services)
        duration_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "[定时任务] 健康检查完成",
            up_count=up_count,
            total=total,
            services=str(statuses),
            duration_ms=round(duration_ms, 1),
        )

        if up_count < total:
            down_services = [k for k, v in statuses.items() if v != "UP"]
            logger.warning(
                "[定时任务] 部分服务不可用",
                down_services=",".join(down_services),
                up_count=up_count,
                total=total,
            )

    except ImportError:
        duration_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "[定时任务] 健康检查跳过(aiohttp未安装)",
            duration_ms=round(duration_ms, 1),
        )
    except Exception as e:
        duration_ms = (time.monotonic() - t0) * 1000
        logger.error(
            "[定时任务] 健康检查失败",
            error=str(e),
            duration_ms=round(duration_ms, 1),
        )
