"""
Execution Service HTTP Client
Bridges strategy signals to order execution
"""

import logging
from typing import Any

import httpx
from core.config import settings

from shared.middleware import get_trace_headers

logger = logging.getLogger(__name__)

EXECUTION_BASE_URL = getattr(settings, "EXECUTION_SERVICE_URL", "http://execution-service:8001")


class ExecutionClient:
    """Client for execution-service API calls"""

    def __init__(self):
        self.base_url = EXECUTION_BASE_URL
        self.timeout = 10.0
        self._api_key = getattr(settings, "EXECUTION_API_KEY", None)

    def _build_headers(self) -> dict[str, str]:
        """构建请求头：合并链路追踪 + API 认证"""
        headers = get_trace_headers()
        if self._api_key:
            headers["X-API-Key"] = self._api_key
        return headers

    async def submit_order(
        self,
        account_id: str,
        ts_code: str,
        direction: str,
        order_type: str,
        price: float | None,
        quantity: int,
        strategy_name: str | None = None,
        source: str = "AUTO",
        trigger_price: float | None = None,
    ) -> dict[str, Any]:
        """Submit order to execution service"""
        payload: dict[str, Any] = {
            "account_id": account_id,
            "ts_code": ts_code,
            "direction": direction,
            "order_type": order_type,
            "price": price,
            "quantity": quantity,
            "strategy_name": strategy_name,
            "source": source,
        }
        if trigger_price is not None:
            payload["trigger_price"] = trigger_price
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=self._build_headers()
            ) as client:
                resp = await client.post(f"{self.base_url}/api/v1/orders/submit", json=payload)
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
        except Exception as e:
            logger.error(f"Failed to submit order: {e}")
            return {"success": False, "error": str(e)}

    async def get_positions(self, account_id: str) -> dict[str, Any]:
        """Get current positions"""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=self._build_headers()
            ) as client:
                resp = await client.get(
                    f"{self.base_url}/api/v1/positions/", params={"account_id": account_id}
                )
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
        except Exception as e:
            logger.error(f"Failed to get positions: {e}")
            return {"success": False, "error": str(e)}

    async def get_positions_summary(self, account_id: str) -> dict[str, Any]:
        """Get positions summary from execution service"""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=self._build_headers()
            ) as client:
                resp = await client.get(
                    f"{self.base_url}/api/v1/positions/summary",
                    params={"account_id": account_id},
                )
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
        except Exception as e:
            logger.error(f"Failed to get positions summary: {e}")
            return {"success": False, "error": str(e)}

    async def cancel_order(self, order_id: str) -> dict[str, Any]:
        """Cancel an order in execution service"""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=self._build_headers()
            ) as client:
                resp = await client.post(f"{self.base_url}/api/v1/orders/{order_id}/cancel")
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
        except Exception as e:
            logger.error(f"Failed to cancel order {order_id}: {e}")
            return {"code": -1, "message": f"撤单失败: {e}", "data": None}

    async def close_position(
        self, ts_code: str, quantity: int, price: float, account_id: str = "REAL_001"
    ) -> dict[str, Any]:
        """Close a position in execution service"""
        payload = {
            "account_id": account_id,
            "ts_code": ts_code,
            "quantity": quantity,
            "price": price,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=self._build_headers()
            ) as client:
                resp = await client.post(f"{self.base_url}/api/v1/positions/close", json=payload)
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
        except Exception as e:
            logger.error(f"Failed to close position {ts_code}: {e}")
            return {"code": -1, "message": f"平仓失败: {e}", "data": None}

    async def check_health(self) -> dict[str, Any]:
        """Probe execution-service /health (timeout 3s)"""
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{self.base_url}/health")
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                raise TypeError("execution-service health 响应不是 dict")
            return data

    async def check_risk(self, ts_code: str) -> dict[str, Any]:
        """Pre-trade risk check"""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=self._build_headers()
            ) as client:
                resp = await client.get(f"{self.base_url}/api/v1/risk/check/{ts_code}")
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
        except Exception as e:
            logger.error(f"Failed to check risk: {e}")
            return {"success": False, "error": str(e)}


# Singleton
execution_client = ExecutionClient()
