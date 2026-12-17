"""数据质量定时任务回归测试：必须委托 DataQualityMonitor.run_check() 单一真源。"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from services.report_scheduler import data_quality_job as dqj
from services.report_scheduler.data_quality_job import _job_data_quality_check


@pytest.mark.asyncio
async def test_job_delegates_to_monitor_run_check():
    monitor = AsyncMock()
    monitor.run_check.return_value = {
        "overall_score": 95,
        "checks": [{"passed": True}, {"passed": False}],
    }
    with patch("services.data_quality.monitor", monitor):
        await _job_data_quality_check()
    monitor.run_check.assert_awaited_once()


@pytest.mark.asyncio
async def test_job_logs_error_and_does_not_raise_when_monitor_fails():
    monitor = AsyncMock()
    monitor.run_check.side_effect = RuntimeError("db down")
    with (
        patch("services.data_quality.monitor", monitor),
        patch.object(dqj.logger, "error") as mock_error,
    ):
        await _job_data_quality_check()
    monitor.run_check.assert_awaited_once()
    mock_error.assert_called_once()
    assert "数据质量检查失败" in mock_error.call_args[0][0]
