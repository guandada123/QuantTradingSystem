"""AI 复盘共享文件写入回归测试：路径派生 + 失败留痕（不再 except pass）。"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from services.scheduler.jobs import ai_jobs

# conftest 的 autouse fixture 会把 ai_jobs._review_share_file 替换为 tmp 路径，
# 这里先保存原始函数供路径解析用例验证真实实现。
_ORIGINAL_REVIEW_SHARE_FILE = ai_jobs._review_share_file


class _DBContext:
    def __enter__(self):
        return MagicMock()

    def __exit__(self, *exc):
        return False


def _positions():
    return [
        {
            "ts_code": "000001.SZ",
            "cost_price": 10.0,
            "current_price": 11.0,
            "profit_loss_ratio": 0.1,
        }
    ]


def _patched_review_env(target):
    mock_ai = AsyncMock()
    mock_ai.call.return_value = MagicMock(
        success=True,
        content="分析报告",
        input_tokens=100,
        output_tokens=50,
        cost=0.01,
    )
    mock_alert = MagicMock(enabled=False)
    return (
        patch("models.database.get_db_session", return_value=_DBContext()),
        patch("repositories.account_repo.get_positions", return_value=_positions()),
        patch("core.config.settings", MagicMock(DEEPSEEK_API_KEY="test")),
        patch("services.ai_client.AIClient", return_value=mock_ai),
        patch("services.feishu_alert.get_alert_service", return_value=mock_alert),
        patch("main.ai_review_completed_today", MagicMock()),
        patch("services.scheduler.jobs.ai_jobs._review_share_file", return_value=target),
    )


def test_review_share_file_resolves_to_existing_shared_dir():
    path = _ORIGINAL_REVIEW_SHARE_FILE()
    assert path.name == "qts_ai_review.json"
    assert path.parent.is_dir()
    assert path.parent.name == "shared"


@pytest.mark.asyncio
async def test_ai_review_writes_share_file(tmp_path):
    target = tmp_path / "qts_ai_review.json"
    patches = _patched_review_env(target)
    for p in patches:
        p.start()
    try:
        await ai_jobs.ai_review()
    finally:
        for p in reversed(patches):
            p.stop()
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["content"] == "分析报告"
    assert data["tokens"] == {"in": 100, "out": 50}


@pytest.mark.asyncio
async def test_ai_review_share_write_failure_logs_warning(tmp_path):
    missing_parent_target = tmp_path / "missing_dir" / "qts_ai_review.json"
    patches = _patched_review_env(missing_parent_target)
    mock_logger = MagicMock()
    patches = (*patches, patch("services.scheduler.jobs.ai_jobs.logger", mock_logger))
    for p in patches:
        p.start()
    try:
        await ai_jobs.ai_review()
    finally:
        for p in reversed(patches):
            p.stop()
    assert mock_logger.warning.called
    assert any("写入失败" in str(c) for c in mock_logger.warning.call_args_list)
