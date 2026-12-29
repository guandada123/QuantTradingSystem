"""回测日报卡片迁移到卡片 JSON 2.0（2026-12-25）。

自定义机器人 webhook 同样支持 2.0（官方「使用自定义机器人发送飞书卡片」示例即
schema 2.0 + body.elements）。回归点：
- 卡结构为 schema 2.0 / config.update_multi / config.summary / body.elements，不含 note
- send_backtest_report 同时更新 header.title 与 config.summary
- _send_card 对 2.0 追加灰色 markdown 页脚到 body.elements；1.0 仍追加 note（兼容）
"""

from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.feishu_alert import FeishuAlertService
from services.report_service import ReportService

SUMMARY = {
    "total_backtests": 10,
    "avg_sharpe": 1.0,
    "positive_strategies": 5,
    "wf_candidates": 10,
    "wf_passed": 3,
}
TOP = [
    {
        "ts_code": "600584.SH",
        "strategy": "macd",
        "sharpe": 1.2,
        "total_return": 5.0,
        "max_drawdown": -2,
        "win_rate": 60,
    }
]
RANK = [{"ts_code": "600584.SH", "best_strategy": "macd", "sharpe": 1.2, "return": 5.0}]


def _card():
    svc = ReportService()
    svc._get_stock_name = lambda code: "测试股"
    return svc._format_feishu_card(SUMMARY, TOP, RANK, {}, "日报")


def _is_v2(card: dict) -> bool:
    return card["card"].get("schema") == "2.0"


def test_backtest_card_is_schema_2_0_with_body_elements():
    card = _card()
    assert card["msg_type"] == "interactive"
    inner = card["card"]
    assert _is_v2(card)
    assert inner["config"]["update_multi"] is True
    assert inner["config"]["summary"]["content"] == "🔬 QuantTradingSystem 日报"
    assert inner["header"]["title"]["content"] == "🔬 QuantTradingSystem 日报"
    assert "elements" not in inner  # 2.0 无顶层 elements
    tags = [e["tag"] for e in inner["body"]["elements"]]
    assert tags == ["markdown", "hr", "markdown", "hr", "markdown", "hr", "markdown"]
    assert all(e["tag"] != "note" for e in inner["body"]["elements"])


def test_disclaimer_is_grey_markdown_footer():
    els = _card()["card"]["body"]["elements"]
    last = els[-1]
    assert last["tag"] == "markdown"
    assert "<font color='grey'>" in last["content"]
    assert "不构成投资建议" in last["content"]


@pytest.mark.asyncio
async def test_send_backtest_report_syncs_summary_with_title():
    service = FeishuAlertService(webhook_url="https://hooks.feishu.cn/hook")
    report = {"feishu_card": _card(), "report_date": "2026-12-25"}
    with patch.object(service, "_send_card", new=AsyncMock(return_value=True)) as mock_send:
        assert await service.send_backtest_report(report, report_type="daily") is True
        sent = mock_send.call_args[0][0]
        title = sent["card"]["header"]["title"]["content"]
        assert title == "🔬 回测日报 · 2026-12-25"
        assert sent["card"]["config"]["summary"]["content"] == title


@pytest.mark.asyncio
async def test_send_card_appends_grey_footer_for_v2():
    with patch("services.feishu_alert.httpx.AsyncClient") as cls:
        inst = AsyncMock()
        cls.return_value = inst
        inst.__aenter__.return_value = inst
        inst.post.return_value = MagicMock()
        inst.post.return_value.status_code = 200
        inst.post.return_value.json.return_value = {"code": 0}
        service = FeishuAlertService(webhook_url="https://hooks.feishu.cn/hook")
        card = _card()
        assert await service._send_card(card) is True
        payload = inst.post.call_args[1]["json"]
        els = payload["card"]["body"]["elements"]
        assert els[-1]["tag"] == "markdown"
        assert els[-1]["content"].startswith("<font color='grey'>🕐 ")
        assert "QuantTradingSystem" in els[-1]["content"]
        assert "note" not in [e.get("tag") for e in els]


@pytest.mark.asyncio
async def test_send_card_keeps_note_for_legacy_v1_card():
    with patch("services.feishu_alert.httpx.AsyncClient") as cls:
        inst = AsyncMock()
        cls.return_value = inst
        inst.__aenter__.return_value = inst
        inst.post.return_value = MagicMock()
        inst.post.return_value.status_code = 200
        inst.post.return_value.json.return_value = {"code": 0}
        service = FeishuAlertService(webhook_url="https://hooks.feishu.cn/hook")
        legacy = {
            "card": {
                "header": {"title": {"tag": "plain_text", "content": "x"}},
                "elements": [],
            }
        }
        assert await service._send_card(legacy) is True
        payload = inst.post.call_args[1]["json"]
        assert payload["card"]["elements"][-1]["tag"] == "note"


def test_backtest_card_uses_fullwidth_cjk_parentheses():
    """2026-12-28：回测卡「股票综合排名」的半角括号包中文改全角（清 FMT014×5）。"""
    svc = ReportService()
    svc._get_stock_name = lambda code: "测试股"
    rank = [
        {
            "ts_code": "000001.SZ",
            "best_strategy": "kdj",
            "sharpe": 1.2,
            "return": 5.0,
            "stability": 33.3,
        },
    ]
    card = svc._format_feishu_card(SUMMARY, TOP, rank, {}, "日报")
    text = "\n".join(
        e.get("content", "") for e in card["card"]["body"]["elements"] if isinstance(e, dict)
    )
    assert "• 测试股(000001.SZ) → **kdj**（夏普 1.2 ⚠️样本外不稳（稳33.3%））" in text
    assert "(夏普" not in text
    assert "(稳" not in text


def test_backtest_card_labels_use_fullwidth_colons():
    """2026-12-29：回测卡标签冒号全角（清 `**生成时间**: ` 等 6 处半角标签冒号）。"""
    svc = ReportService()
    svc._get_stock_name = lambda code: "测试股"
    card = svc._format_feishu_card(SUMMARY, TOP, [], {}, "日报")
    text = "\n".join(
        e.get("content", "") for e in card["card"]["body"]["elements"] if isinstance(e, dict)
    )
    assert "**生成时间**：" in text
    assert "**回测总数**：" in text
    assert "**正收益占比**：" in text
    assert "**Walk-Forward 验证**：" in text
    assert "**: " not in text
