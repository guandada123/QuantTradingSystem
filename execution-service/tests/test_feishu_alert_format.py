"""飞书告警卡片格式回归（2026-12-25）。

覆盖：
- 订单被拒绝标题 ⚠️ 带 VS16
- 持仓异常正文「股票」用名称(代码)、字段「盈亏率」而非「盈亏比」
- 生命周期通知/系统异常：正文已有时间字段时页脚不再重复时间
- 页脚分隔符统一全角 ｜，不出现 ASCII |
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.feishu_alert import FeishuAlertService


@pytest.fixture
def mock_client():
    with patch("services.feishu_alert.httpx.AsyncClient") as MockAC:
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"code": 0}
        client = AsyncMock()
        client.post = AsyncMock(return_value=resp)
        MockAC.return_value.__aenter__.return_value = client
        yield client


def _service():
    return FeishuAlertService(webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test")


def _footer_text(card: dict) -> str:
    for el in reversed(card["card"]["body"]["elements"]):
        content = el.get("content", "")
        if isinstance(content, str) and content.startswith("<font color='grey'>"):
            return content.removeprefix("<font color='grey'>").removesuffix("</font>")
    return ""


@pytest.mark.asyncio
async def test_order_rejected_title_has_vs16(mock_client):
    await _service().send_order_rejected(
        {"ts_code": "600584.SH", "direction": "BUY", "quantity": 100, "price": 50.0},
        "资金不足",
    )
    card = mock_client.post.call_args.kwargs["json"]
    title = card["card"]["header"]["title"]["content"]
    assert title.startswith("⚠️")
    assert not title.startswith("⚠ ")


@pytest.mark.asyncio
async def test_position_alert_uses_named_stock_and_pnl_rate(mock_client):
    await _service().send_position_alert(
        {"ts_code": "600584.SH", "cost_price": 10.0, "current_price": 5.0, "quantity": 200},
        "止损触发",
    )
    card = mock_client.post.call_args.kwargs["json"]
    md = card["card"]["body"]["elements"][0]["content"]
    assert "长电科技(600584.SH)" in md
    assert "**股票**: 600584.SH" not in md
    assert "**盈亏率**" in md
    assert "盈亏比" not in md


@pytest.mark.asyncio
async def test_lifecycle_notice_footer_no_duplicate_time(mock_client):
    await _service().send_lifecycle_notice("execution-service", "服务已启动")
    card = mock_client.post.call_args.kwargs["json"]
    body = card["card"]["body"]["elements"][0]["content"]
    footer = _footer_text(card)
    assert "**时间**：" in body
    assert "🕐" not in footer
    assert footer.startswith("ExecutionService")
    assert "|" not in footer


@pytest.mark.asyncio
async def test_system_error_footer_no_duplicate_time(mock_client):
    await _service().send_system_error("execution-service", "boom")
    card = mock_client.post.call_args.kwargs["json"]
    footer = _footer_text(card)
    assert "🕐" not in footer
    assert "|" not in footer
    assert "ExecutionService" in footer


@pytest.mark.asyncio
async def test_other_footer_keeps_time_and_uses_fullwidth_bar(mock_client):
    await _service().send_position_alert(
        {"ts_code": "600584.SH", "cost_price": 10.0, "current_price": 5.0, "quantity": 200},
        "止损触发",
    )
    card = mock_client.post.call_args.kwargs["json"]
    footer = _footer_text(card)
    assert "🕐" in footer
    assert "｜" in footer
    assert "|" not in footer


@pytest.mark.asyncio
async def test_alert_card_is_schema_2_0_without_note(mock_client):
    await _service().send_order_filled(
        {
            "direction": "BUY",
            "ts_code": "600584.SH",
            "price": 50.0,
            "quantity": 100,
            "amount": 5000.0,
            "commission": 5.0,
            "tax": 0.0,
            "order_id": "ORD_1",
        }
    )
    card = mock_client.post.call_args.kwargs["json"]["card"]
    assert card["schema"] == "2.0"
    assert card["config"]["update_multi"] is True
    assert card["config"]["summary"]["content"] == card["header"]["title"]["content"]
    els = card["body"]["elements"]
    assert "elements" not in card
    assert all(e.get("tag") != "note" for e in els)
    assert any("订单号：ORD_1" in e.get("content", "") for e in els)


@pytest.mark.asyncio
async def test_order_filled_uses_fullwidth_label_colons(mock_client):
    """2026-12-29：成交卡标签冒号统一全角（13:10 实发卡 `订单号:` 半角命中）。"""
    await _service().send_order_filled(
        {
            "direction": "BUY",
            "ts_code": "002049.SZ",
            "account_id": "SIM_001",
            "price": 53.91,
            "quantity": 900,
            "amount": 48519.0,
            "commission": 14.56,
            "tax": 0.0,
            "order_id": "ORD_bbe7f5c6556c",
        }
    )
    card = mock_client.post.call_args.kwargs["json"]["card"]
    els = card["body"]["elements"]
    md = els[0]["content"]
    assert "**账户**：模拟盘（SIM_001）" in md
    assert "**成交价**：¥53.91" in md
    assert "**: " not in md
    note = "".join(e.get("content", "") for e in els if e.get("tag") == "markdown")
    assert "订单号：ORD_bbe7f5c6556c" in note
    assert "订单号: " not in note
