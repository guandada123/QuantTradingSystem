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
    for el in card["card"]["elements"]:
        if el.get("tag") == "note":
            return el["elements"][0]["content"]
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
    md = card["card"]["elements"][0]["content"]
    assert "长电科技(600584.SH)" in md
    assert "**股票**: 600584.SH" not in md
    assert "**盈亏率**" in md
    assert "盈亏比" not in md


@pytest.mark.asyncio
async def test_lifecycle_notice_footer_no_duplicate_time(mock_client):
    await _service().send_lifecycle_notice("execution-service", "服务已启动")
    card = mock_client.post.call_args.kwargs["json"]
    body = card["card"]["elements"][0]["content"]
    footer = _footer_text(card)
    assert "**时间**:" in body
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
