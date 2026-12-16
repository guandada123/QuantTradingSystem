"""
策略服务客户端 — 通过 HTTP 调用 strategy-service
提供选股扫描和策略配置查询能力
"""

import logging
from typing import Any

import httpx
from core.config import settings

from shared.middleware import get_trace_headers

logger = logging.getLogger(__name__)


class StrategyClient:
    """strategy-service HTTP 客户端

    封装与策略服务的所有 HTTP 通信，自动传播 trace_id。
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout: int = 30,
        api_key: str | None = None,
    ):
        self.base_url = (base_url or settings.STRATEGY_SERVICE_URL).rstrip("/")
        self.timeout = timeout
        # strategy-service 所有 /api/v1 路由均挂了 get_current_user（X-API-Key 或 JWT），
        # ai-scheduler 属服务间调用 → 统一带 X-API-Key（与 strategy-service 的 API_KEYS 同源）。
        self.api_key = api_key if api_key is not None else settings.STRATEGY_SERVICE_API_KEY

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            **(get_trace_headers() or {}),
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    async def scan_stocks(
        self,
        limit: int = 100,
        strategy_ids: list[str] | None = None,
        ts_codes: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """调用策略服务执行选股扫描

        2026-12-16 审计修复：旧实现 POST /api/v1/strategies/scan 在策略服务中不存在
        （恒 404）；实际端点为 /api/v1/ai/scan，请求字段为 pool / strategies。
        同时校验 HTTP 200 响应体的 success=false（否则整个扫描任务会被误标 completed 0 只）。

        Args:
            limit: 返回候选股票上限（服务端当前最多扫描 10 只）
            strategy_ids: 要使用的策略 ID 列表（None=默认）
            ts_codes: 要扫描的股票代码列表（None=默认股票池）

        Returns:
            候选股票列表，每项包含 ts_code/score/signal/best_strategy 等字段

        Raises:
            httpx.HTTPError: HTTP 调用失败
            RuntimeError: 响应体 success=false 或结构异常
        """
        payload: dict[str, Any] = {"limit": limit}
        if strategy_ids:
            payload["strategies"] = strategy_ids
        if ts_codes:
            payload["pool"] = ts_codes

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/ai/scan",
                json=payload,
                headers=self._headers(),
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise TypeError(f"AI 扫描响应结构异常: {type(data).__name__}")
            if data.get("success") is False:
                raise RuntimeError(str(data.get("message") or "AI 扫描失败"))
            # 兼容不同响应格式
            raw_results: Any = data.get("data", data.get("results", []))
            if not isinstance(raw_results, list):
                raise TypeError("AI 扫描响应 data 不是列表")
            return raw_results

    async def get_realtime_quote(self, ts_code: str) -> dict[str, Any] | None:
        """获取个股/指数实时行情（GET /api/v1/stocks/realtime/{ts_code}）。

        响应契约：{"code": 0, "data": {...}}；code != 0 或 data 非 dict 返回 None。
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/stocks/realtime/{ts_code}",
                headers=self._headers(),
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise TypeError("实时行情响应结构异常")
            data = payload.get("data")
            if payload.get("code") != 0 or not isinstance(data, dict):
                logger.warning("实时行情 %s 返回异常: %s", ts_code, payload)
                return None
            return data

    async def get_strategy_config(self, strategy_id: str) -> dict[str, Any]:
        """获取策略配置详情

        Args:
            strategy_id: 策略 ID（如 "ma-cross"、"breakout"）

        Returns:
            策略配置字典

        Raises:
            httpx.HTTPError: HTTP 调用失败
            ValueError: 策略不存在
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/strategies/{strategy_id}",
                headers=self._headers(),
            )
            response.raise_for_status()
            data = response.json()
            result_dict: dict[str, Any] = data.get("data", data)
            return result_dict
