"""/api/v1/scheduler/health-monitor/test-alert 端点真实性回归测试。

旧实现是假发送 stub（不发任何请求恒返回「测试告警已发送」）；
修复后：无 Webhook → 503；send_alert 返回 False → 502；成功 → 200 且确实调用 send_alert。
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from main import app

from shared.auth import get_current_user

client = TestClient(app)


@pytest.fixture(autouse=True)
def override_auth():
    """绕过 /api/v1 鉴权依赖（鉴权本身由 test_auth.py 覆盖）。"""
    app.dependency_overrides[get_current_user] = lambda: {"id": "test-user", "role": "admin"}
    yield
    app.dependency_overrides.pop(get_current_user, None)


def test_test_alert_without_webhook_returns_503():
    alert = MagicMock(enabled=False)
    with (
        patch("core.config.settings", MagicMock(FEISHU_WEBHOOK=None)),
        patch("services.feishu_alert.get_alert_service", return_value=alert),
    ):
        resp = client.post("/api/v1/scheduler/health-monitor/test-alert")
    assert resp.status_code == 503
    assert "未配置" in resp.json()["detail"]


def test_test_alert_push_false_returns_502():
    alert = MagicMock(enabled=True)
    alert.send_alert = AsyncMock(return_value=False)
    with (
        patch("core.config.settings", MagicMock(FEISHU_WEBHOOK="https://example.invalid/hook")),
        patch("services.feishu_alert.get_alert_service", return_value=alert),
    ):
        resp = client.post("/api/v1/scheduler/health-monitor/test-alert")
    assert resp.status_code == 502
    assert "发送失败" in resp.json()["detail"]
    alert.send_alert.assert_awaited_once()


def test_test_alert_success_returns_200_and_calls_send():
    alert = MagicMock(enabled=True)
    alert.send_alert = AsyncMock(return_value=True)
    with (
        patch("core.config.settings", MagicMock(FEISHU_WEBHOOK="https://example.invalid/hook")),
        patch("services.feishu_alert.get_alert_service", return_value=alert),
    ):
        resp = client.post("/api/v1/scheduler/health-monitor/test-alert")
    assert resp.status_code == 200
    assert "测试告警已发送" in resp.json()["message"]
    alert.send_alert.assert_awaited_once()
