"""execution 兼容路由真实性回归测试（orders.html / 告警页依赖）。

2026-12-16 审计修复：
  - /v1/orders/submit 原返回 MOCK_ 假订单号 → 转发 execution-service 真实下单
  - /v1/positions/summary 原硬编码 available_cash=100000、total_assets=市值+100000
    → 读 accounts 表真实数据
  - /v1/orders/{id}/cancel、/v1/positions/close 原 404 → 补齐代理
  - /health 原因 execution_client 无 check_health 恒返回 healthy → 真实探测，失败 503
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from main import app
from services.execution_client import execution_client

from shared.auth import get_current_user

client = TestClient(app)


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user", "role": "admin"}
    yield
    app.dependency_overrides.pop(get_current_user, None)


def test_compat_summary_uses_real_account_data():
    real = {
        "total_assets": 41409.98,
        "available_cash": 9687.98,
        "market_value": 31722.0,
        "total_profit_loss": -15618.8,
        "total_profit_loss_ratio": -0.2737,
        "currency": "CNY",
    }
    with (
        patch("api.execution.get_db_session") as mock_db,
        patch("repositories.account_repo.get_account_summary", return_value=real),
    ):
        mock_db.return_value.__enter__.return_value = MagicMock()
        resp = client.get("/api/v1/execution/v1/positions/summary?account_id=REAL_001")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["total_assets"] == 41409.98
    assert data["available_cash"] == 9687.98
    assert data["market_value"] == 31722.0
    assert data["day_pnl"] == -15618.8


def test_compat_summary_missing_account_returns_error():
    with (
        patch("api.execution.get_db_session") as mock_db,
        patch("repositories.account_repo.get_account_summary", return_value=None),
    ):
        mock_db.return_value.__enter__.return_value = MagicMock()
        resp = client.get("/api/v1/execution/v1/positions/summary?account_id=NOPE")
    assert resp.json()["code"] == -1


def test_compat_submit_proxies_real_order_not_mock():
    result = {"code": 0, "data": {"order_id": "REAL-ORD-1", "status": "FILLED"}}
    with patch.object(
        execution_client, "submit_order", new=AsyncMock(return_value=result)
    ) as mock_submit:
        resp = client.post(
            "/api/v1/execution/v1/orders/submit",
            json={
                "ts_code": "600519.SH",
                "direction": "BUY",
                "order_type": "STOP",
                "price": 1500.0,
                "quantity": 100,
                "trigger_price": 1490.0,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["order_id"] == "REAL-ORD-1"
    assert "MOCK" not in str(body)
    mock_submit.assert_awaited_once()
    kwargs = mock_submit.call_args.kwargs
    assert kwargs["source"] == "MANUAL"
    assert kwargs["trigger_price"] == 1490.0
    assert kwargs["price"] == 1500.0


def test_compat_submit_transport_failure_returns_code_minus_one():
    with patch.object(
        execution_client,
        "submit_order",
        new=AsyncMock(return_value={"success": False, "error": "Connection refused"}),
    ):
        resp = client.post(
            "/api/v1/execution/v1/orders/submit",
            json={"ts_code": "000001.SZ", "direction": "SELL"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == -1
    assert "Connection refused" in body["message"]


def test_compat_submit_rejected_order_returns_code_minus_one():
    result = {
        "code": 0,
        "success": False,
        "data": {
            "order_id": "REJ-ORD-1",
            "status": "REJECTED",
            "execution": {"success": False, "error": "资金不足"},
        },
    }
    with patch.object(execution_client, "submit_order", new=AsyncMock(return_value=result)):
        resp = client.post(
            "/api/v1/execution/v1/orders/submit",
            json={"ts_code": "600519.SH", "direction": "BUY", "price": 1500.0, "quantity": 100},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == -1
    assert body["success"] is False
    assert "资金不足" in body["message"]


def test_compat_submit_empty_data_returns_code_minus_one():
    with patch.object(
        execution_client, "submit_order", new=AsyncMock(return_value={"code": 0, "data": {}})
    ):
        resp = client.post(
            "/api/v1/execution/v1/orders/submit",
            json={"ts_code": "600519.SH", "direction": "BUY", "price": 1500.0, "quantity": 100},
        )
    body = resp.json()
    assert body["code"] == -1
    assert body["message"] == "下单响应缺少订单数据"


def test_compat_cancel_proxies():
    result = {"code": 0, "data": {"order_id": "ORD-1", "status": "CANCELLED"}}
    with patch.object(
        execution_client, "cancel_order", new=AsyncMock(return_value=result)
    ) as mock_cancel:
        resp = client.post("/api/v1/execution/v1/orders/ORD-1/cancel")
    assert resp.json()["code"] == 0
    mock_cancel.assert_awaited_once_with("ORD-1")


def test_compat_close_proxies():
    result = {"code": 0, "data": {"success": True}}
    with patch.object(
        execution_client, "close_position", new=AsyncMock(return_value=result)
    ) as mock_close:
        resp = client.post(
            "/api/v1/execution/v1/positions/close",
            json={"ts_code": "600584.SH", "quantity": 300, "price": 55.69},
        )
    assert resp.json()["code"] == 0
    mock_close.assert_awaited_once_with(
        ts_code="600584.SH", quantity=300, price=55.69, account_id="REAL_001"
    )


def test_execution_health_healthy_returns_200():
    with patch.object(
        execution_client,
        "check_health",
        new=AsyncMock(return_value={"status": "healthy", "service": "execution-service"}),
    ):
        resp = client.get("/api/v1/execution/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


def test_execution_health_unreachable_returns_503():
    with patch.object(
        execution_client, "check_health", new=AsyncMock(side_effect=RuntimeError("boom"))
    ):
        resp = client.get("/api/v1/execution/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["execution_service"] == "unreachable"


def test_execution_health_non_healthy_payload_returns_503():
    with patch.object(
        execution_client,
        "check_health",
        new=AsyncMock(return_value={"status": "starting"}),
    ):
        resp = client.get("/api/v1/execution/health")
    assert resp.status_code == 503
    assert resp.json()["status"] == "degraded"
