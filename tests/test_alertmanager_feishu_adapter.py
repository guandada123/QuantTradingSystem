"""Alertmanager→飞书适配器回归测试（不依赖网络/容器）。

覆盖 2026-12-16 审计修复：
  - HTTP 200 但飞书业务 code/StatusCode 非 0 → 判失败（不再只看 HTTP 状态）
  - 兼容 code 与旧字段 StatusCode
  - 飞书发送失败时 /webhook 返回 502（Alertmanager 只对非 2xx 重试），
    不再返回 200 + "failed" 导致告警被当作已送达而静默丢弃
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

MODULE_PATH = Path(__file__).resolve().parents[1] / "monitoring" / "alertmanager_feishu_adapter.py"
spec = importlib.util.spec_from_file_location("alertmanager_feishu_adapter_under_test", MODULE_PATH)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


def _resp(status=200, payload=None, text="", json_error=None):
    def _json():
        if json_error is not None:
            raise json_error
        return payload

    return SimpleNamespace(status_code=status, text=text, json=_json)


class _FakeRequest:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


def _alert_body():
    return {
        "status": "firing",
        "alerts": [
            {
                "labels": {"alertname": "TestAlert", "severity": "critical"},
                "annotations": {"summary": "disk full"},
                "status": "firing",
            }
        ],
    }


def test_verify_accepts_code_zero():
    ok, _ = adapter.verify_feishu_response(_resp(payload={"code": 0}))
    assert ok is True


def test_verify_accepts_legacy_status_code_zero():
    ok, _ = adapter.verify_feishu_response(
        _resp(payload={"StatusCode": 0, "StatusMessage": "success"})
    )
    assert ok is True


def test_verify_rejects_business_error_with_http_200():
    ok, detail = adapter.verify_feishu_response(
        _resp(payload={"code": 19024, "msg": "Key Words Not Found"})
    )
    assert ok is False
    assert "19024" in detail


def test_verify_rejects_non_200_non_json_and_missing_code():
    ok, detail = adapter.verify_feishu_response(_resp(status=500, text="internal error"))
    assert ok is False
    assert "500" in detail

    ok, _ = adapter.verify_feishu_response(_resp(json_error=ValueError("bad json")))
    assert ok is False

    ok, _ = adapter.verify_feishu_response(_resp(payload={"foo": 1}))
    assert ok is False

    ok, _ = adapter.verify_feishu_response(_resp(payload=["not", "a", "dict"]))
    assert ok is False


def test_webhook_returns_502_when_feishu_send_fails(monkeypatch):
    monkeypatch.setattr(adapter, "FEISHU_WEBHOOK", "https://example.invalid/hook")

    async def fake_send(card):
        return False

    monkeypatch.setattr(adapter, "send_feishu_card", fake_send)
    resp = asyncio.run(adapter.handle_alertmanager_webhook(_FakeRequest(_alert_body())))
    assert resp.status_code == 502
    assert json.loads(resp.body)["status"] == "failed"


def test_webhook_returns_200_when_feishu_send_succeeds(monkeypatch):
    monkeypatch.setattr(adapter, "FEISHU_WEBHOOK", "https://example.invalid/hook")

    async def fake_send(card):
        return True

    monkeypatch.setattr(adapter, "send_feishu_card", fake_send)
    resp = asyncio.run(adapter.handle_alertmanager_webhook(_FakeRequest(_alert_body())))
    assert resp.status_code == 200
    assert json.loads(resp.body)["status"] == "sent"


def test_alert_card_is_schema_2_0():
    card = adapter.format_alert_card(_alert_body()["alerts"][0], "firing")
    assert card["schema"] == "2.0"
    assert card["config"]["update_multi"] is True
    assert card["config"]["summary"]["content"] == card["header"]["title"]["content"]
    assert "elements" not in card
    els = card["body"]["elements"]
    assert [e["tag"] for e in els] == ["markdown", "hr", "hr", "markdown"]
    assert els[0]["content"] == "**disk full**"
    assert els[-1]["content"].startswith("<font color='grey'>QuantTradingSystem")


def test_group_summary_card_is_schema_2_0():
    alerts = _alert_body()["alerts"] + [
        {
            "labels": {"alertname": "OtherAlert", "severity": "warning"},
            "annotations": {"summary": "cpu high"},
            "status": "resolved",
        }
    ]
    card = adapter.format_group_summary(alerts, "firing")
    assert card["schema"] == "2.0"
    assert card["config"]["summary"]["content"] == card["header"]["title"]["content"]
    els = card["body"]["elements"]
    assert [e["tag"] for e in els] == ["markdown", "hr", "markdown"]
    assert "<font color='grey'>QuantTradingSystem" in els[-1]["content"]
    assert "TestAlert" in els[0]["content"]
