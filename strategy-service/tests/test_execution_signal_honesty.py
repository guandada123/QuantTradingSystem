"""signal-execute 返回真实性与订单列表错误码回归测试。

修复前：execute_signal 顶层恒返回 success=True（即使 execution-service 返回
{"code": -1, "message": "风控拦截"} 或传输失败），且告警只认 success is False，会把
风控拦截当成功发「订单已自动执行」；订单列表 DB 异常返回 code 0 空数组。
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from core.config import settings
from fastapi.testclient import TestClient
from main import app
from services.execution_client import execution_client

from shared.auth import get_current_user

client = TestClient(app)

BODY = {
    "ts_code": "600584.SH",
    "direction": "BUY",
    "price": 55.69,
    "quantity": 100,
    "account_id": "REAL_001",
}


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user", "role": "admin"}
    yield
    app.dependency_overrides.pop(get_current_user, None)


def test_execution_error_helper():
    from api.execution import _execution_error

    assert _execution_error({"code": 0, "data": {"status": "FILLED"}}) is None
    assert (
        _execution_error(
            {
                "code": 0,
                "success": True,
                "data": {"status": "FILLED", "execution": {"success": True}},
            }
        )
        is None
    )
    assert _execution_error({"success": True}) is None
    assert _execution_error({"code": 0, "data": {}}) == "下单响应缺少订单数据"
    assert _execution_error({"code": 0}) == "下单响应缺少订单数据"
    assert (
        _execution_error(
            {
                "code": 0,
                "data": {
                    "status": "REJECTED",
                    "execution": {"success": False, "error": "资金不足"},
                },
            }
        )
        == "资金不足"
    )
    assert (
        _execution_error(
            {"code": 0, "data": {"status": "REJECTED", "execution": {"success": False}}}
        )
        == "订单被拒绝(status=REJECTED)"
    )
    assert (
        _execution_error({"code": 0, "data": {"status": "FILLED", "execution": {"success": False}}})
        == "订单未成交(status=FILLED)"
    )
    assert (
        _execution_error({"code": 0, "success": True, "data": {"status": "REJECTED"}})
        == "订单被拒绝(status=REJECTED)"
    )
    assert (
        _execution_error({"code": 0, "data": {"order_id": "X"}})
        == "下单响应缺少可确认的成交状态(status=missing)"
    )
    assert _execution_error({"code": -1, "message": "风控拦截"}) == "风控拦截"
    assert (
        _execution_error({"success": False, "error": "Connection refused"}) == "Connection refused"
    )
    assert _execution_error(["bad"]) == "execution-service 返回结构异常"
    assert _execution_error({}) == "下单响应缺少成功标识"


def test_signal_execute_disabled_returns_notify_only():
    with patch.object(settings, "AUTO_EXECUTE_SIGNALS", False):
        resp = client.post("/api/v1/execution/signal-execute", json=BODY)
    body = resp.json()
    assert body["success"] is False
    assert body["mode"] == "notify_only"


def _post_signal(result: dict):
    alert = MagicMock(enabled=True)
    alert.send_alert = AsyncMock(return_value=True)
    with (
        patch.object(settings, "AUTO_EXECUTE_SIGNALS", True),
        patch.object(execution_client, "submit_order", new=AsyncMock(return_value=result)),
        patch("services.feishu_alert.get_alert_service", return_value=alert),
    ):
        resp = client.post("/api/v1/execution/signal-execute", json=BODY)
    return resp, alert


def test_signal_execute_success_alerts_signal():
    resp, alert = _post_signal({"code": 0, "data": {"order_id": "ORD1", "status": "FILLED"}})
    assert resp.json()["success"] is True
    alert.send_alert.assert_awaited_once()
    assert "信号已自动执行" in alert.send_alert.await_args.kwargs["title"]


def test_signal_execute_risk_blocked_is_failure_and_warns():
    resp, alert = _post_signal({"code": -1, "message": "风控拦截", "data": {"allowed": False}})
    body = resp.json()
    assert body["success"] is False
    assert body["error"] == "风控拦截"
    assert "下单失败" in body["message"]
    alert.send_alert.assert_awaited_once()
    assert alert.send_alert.await_args.kwargs["title"].startswith("信号执行失败")
    assert "风控拦截" in alert.send_alert.await_args.kwargs["content"]


def test_signal_execute_transport_failure_returns_false():
    resp, _ = _post_signal({"success": False, "error": "Connection refused"})
    body = resp.json()
    assert body["success"] is False
    assert body["error"] == "Connection refused"


def test_signal_execute_rejected_payload_is_failure_and_warns():
    resp, alert = _post_signal(
        {
            "code": 0,
            "success": False,
            "data": {
                "order_id": "REJ1",
                "status": "REJECTED",
                "execution": {"success": False, "error": "资金不足"},
            },
        }
    )
    body = resp.json()
    assert body["success"] is False
    assert body["error"] == "资金不足"
    assert "下单失败" in body["message"]
    alert.send_alert.assert_awaited_once()
    assert alert.send_alert.await_args.kwargs["title"].startswith("信号执行失败")


def test_signal_execute_rejected_without_error_text_still_warns():
    resp, alert = _post_signal(
        {
            "code": 0,
            "data": {"order_id": "REJ2", "status": "REJECTED", "execution": {"success": False}},
        }
    )
    body = resp.json()
    assert body["success"] is False
    assert body["error"] == "订单被拒绝(status=REJECTED)"
    assert alert.send_alert.await_args.kwargs["title"].startswith("信号执行失败")


def test_signal_execute_empty_data_is_failure():
    resp, alert = _post_signal({"code": 0, "data": {}})
    body = resp.json()
    assert body["success"] is False
    assert body["error"] == "下单响应缺少订单数据"
    alert.send_alert.assert_awaited_once()
    assert alert.send_alert.await_args.kwargs["title"].startswith("信号执行失败")


def test_orders_compat_db_error_returns_code_minus_one():
    with patch("api.execution.get_db_session", side_effect=RuntimeError("db down")):
        resp = client.get("/api/v1/execution/v1/orders/?account_id=REAL_001")
    body = resp.json()
    assert body["code"] == -1
    assert "订单查询失败" in body["message"]


def test_compose_auto_execute_defaults_false():
    """docker-compose 不得把 AUTO_EXECUTE_SIGNALS 硬编码为 true（1-5 回归）。"""
    from pathlib import Path

    compose = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    if not compose.exists():
        pytest.skip("docker-compose.yml not present in this test checkout")
    text = compose.read_text(encoding="utf-8")
    assert "- AUTO_EXECUTE_SIGNALS=${AUTO_EXECUTE_SIGNALS:-false}" in text
    assert "- AUTO_EXECUTE_SIGNALS=true" not in text
