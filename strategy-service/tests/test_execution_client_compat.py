"""ExecutionClient 新增方法单测：check_health / summary / cancel / close / trigger_price。"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.fixture
def client():
    from services.execution_client import ExecutionClient

    return ExecutionClient()


def _mock_http(method: str, response):
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_resp = MagicMock()
    mock_resp.json.return_value = response
    mock_resp.raise_for_status.return_value = None
    setattr(mock_client, method, AsyncMock(return_value=mock_resp))
    return mock_client


@pytest.mark.asyncio
async def test_check_health_success(client):
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_cls.return_value = _mock_http("get", {"status": "healthy"})
        assert await client.check_health() == {"status": "healthy"}


@pytest.mark.asyncio
async def test_check_health_non_dict_raises(client):
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_cls.return_value = _mock_http("get", ["bad"])
        with pytest.raises(TypeError):
            await client.check_health()


@pytest.mark.asyncio
async def test_get_positions_summary_success_and_error(client):
    payload = {"code": 0, "data": {"total_market_value": 1.0}}
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = _mock_http("get", payload)
        mock_cls.return_value = mock_http
        assert await client.get_positions_summary("REAL_001") == payload
        mock_http.get.assert_awaited_once()
        assert mock_http.get.call_args[0][0].endswith("/api/v1/positions/summary")
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = AsyncMock()
        mock_http.__aenter__.return_value = mock_http
        mock_http.get.side_effect = Exception("boom")
        mock_cls.return_value = mock_http
        result = await client.get_positions_summary("REAL_001")
        assert result["success"] is False and "boom" in result["error"]


@pytest.mark.asyncio
async def test_cancel_order_success_and_error(client):
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = _mock_http("post", {"code": 0, "data": {"status": "CANCELLED"}})
        mock_cls.return_value = mock_http
        assert (await client.cancel_order("ORD1"))["code"] == 0
        assert mock_http.post.call_args[0][0].endswith("/api/v1/orders/ORD1/cancel")
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = AsyncMock()
        mock_http.__aenter__.return_value = mock_http
        mock_http.post.side_effect = Exception("timeout")
        mock_cls.return_value = mock_http
        result = await client.cancel_order("ORD1")
        assert result["code"] == -1 and "撤单失败" in result["message"]


@pytest.mark.asyncio
async def test_close_position_payload_and_error(client):
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = _mock_http("post", {"code": 0, "data": {"success": True}})
        mock_cls.return_value = mock_http
        assert (await client.close_position("600584.SH", 300, 55.69))["code"] == 0
        kwargs = mock_http.post.call_args[1]
        assert kwargs["json"] == {
            "account_id": "REAL_001",
            "ts_code": "600584.SH",
            "quantity": 300,
            "price": 55.69,
        }
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = AsyncMock()
        mock_http.__aenter__.return_value = mock_http
        mock_http.post.side_effect = Exception("down")
        mock_cls.return_value = mock_http
        result = await client.close_position("600584.SH", 300, 55.69)
        assert result["code"] == -1 and "平仓失败" in result["message"]


@pytest.mark.asyncio
async def test_submit_order_includes_trigger_price_only_when_given(client):
    with patch("services.execution_client.httpx.AsyncClient") as mock_cls:
        mock_http = _mock_http("post", {"code": 0, "data": {}})
        mock_cls.return_value = mock_http
        await client.submit_order(
            account_id="REAL_001",
            ts_code="600519.SH",
            direction="BUY",
            order_type="STOP",
            price=1500.0,
            quantity=100,
            trigger_price=1490.0,
        )
        assert mock_http.post.call_args[1]["json"]["trigger_price"] == 1490.0
        await client.submit_order(
            account_id="REAL_001",
            ts_code="600519.SH",
            direction="BUY",
            order_type="LIMIT",
            price=1500.0,
            quantity=100,
        )
        assert "trigger_price" not in mock_http.post.call_args[1]["json"]
