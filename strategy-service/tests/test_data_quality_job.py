"""数据质量定时任务的日期解析与指标更新回归测试。"""

from __future__ import annotations

from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest
from services.report_scheduler import data_quality_job as dqj

from shared.trading_calendar import CN_TZ


def test_coerce_trade_date_accepts_date_datetime_and_strings():
    assert dqj._coerce_trade_date(date(2026, 12, 16)) == date(2026, 12, 16)
    assert dqj._coerce_trade_date(datetime(2026, 12, 16, 10, 30)) == date(2026, 12, 16)
    assert dqj._coerce_trade_date("20261216") == date(2026, 12, 16)
    assert dqj._coerce_trade_date("2026-12-16") == date(2026, 12, 16)
    assert dqj._coerce_trade_date(None) is None
    with pytest.raises(ValueError):
        dqj._coerce_trade_date("not-a-date")


@pytest.mark.asyncio
async def test_job_updates_prometheus_metrics_for_date_column():
    """PostgreSQL DATE 返回值（datetime.date）应正常更新指标，不再被静默跳过。"""
    db = MagicMock()
    row_latest = MagicMock()
    row_latest.fetchone.return_value = (date(2026, 12, 16),)
    row_nulls = MagicMock()
    row_nulls.fetchone.return_value = (2,)
    db.execute.side_effect = [row_latest, row_nulls]
    ctx = MagicMock()
    ctx.__enter__.return_value = db
    ctx.__exit__.return_value = False

    freshness = MagicMock()
    gap = MagicMock()
    score = MagicMock()
    online = MagicMock()
    anomaly = MagicMock()

    fixed_now = datetime(2026, 12, 17, 12, 0, tzinfo=CN_TZ)
    with (
        patch("models.database.get_db_session", return_value=ctx),
        patch.object(dqj, "to_beijing", return_value=fixed_now),
        patch("services.data_quality.data_freshness_seconds", freshness),
        patch("services.data_quality.data_gap_count", gap),
        patch("services.data_quality.data_quality_score", score),
        patch("services.data_quality.source_online", online),
        patch("services.data_quality.data_anomaly_count", anomaly),
    ):
        await dqj._job_data_quality_check()

    freshness.labels.assert_called_once_with(data_source="daily_quote")
    assert freshness.labels.return_value.set.call_args[0][0] == pytest.approx(36 * 3600)
    gap.labels.return_value.set.assert_called_once_with(2)
    # days_behind = 1, null_count = 2 → 100 - 10 - 2 = 88
    score.labels.return_value.set.assert_called_once_with(88)
    online.labels.return_value.set.assert_called_once_with(1)
    anomaly.labels.assert_called_once_with(data_source="daily_quote", anomaly_type="null_value")
    anomaly.labels.return_value.inc.assert_called_once_with(2)
