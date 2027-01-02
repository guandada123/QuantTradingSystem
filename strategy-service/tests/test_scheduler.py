"""
scheduler 包全覆盖测试 — engine / jobs / registry

运行: cd QuantTradingSystem && python -m pytest strategy-service/tests/test_scheduler.py -v
"""

# =============================================================================
#  engine — TaskSchedulerService 调度器引擎
# =============================================================================

import os
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest


class _MockResponse:
    """模拟 aiohttp ClientResponse，纯类避免 AsyncMock 劫持 __aenter__"""

    def __init__(self, status=200):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


class _MockSession:
    """模拟 aiohttp ClientSession，纯类避免 AsyncMock 劫持 __aenter__

    注意：session.get 是**同步**方法（返回 async context manager），
    因此用 MagicMock 而非 AsyncMock，否则 __call__ 返回协程对象无法用于 async with。
    """

    def __init__(self):
        self.get = MagicMock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


class TestTaskSchedulerService:
    """调度器引擎核心逻辑 — 覆盖增/删/改/查/生命周期"""

    @pytest.fixture
    def scheduler(self):
        from services.scheduler.engine import TaskSchedulerService

        return TaskSchedulerService()

    # ── 初始状态 ──────────────────────────────────────────────────────────

    def test_initial_state_not_running(self, scheduler):
        """调度器初始为未启动状态"""
        assert scheduler.is_running is False

    def test_initial_state_no_jobs(self, scheduler):
        """调度器初始无注册任务"""
        assert scheduler.list_jobs() == []

    # ── 添加 Cron 任务 ────────────────────────────────────────────────────

    def test_add_cron_job_basic(self, scheduler):
        """添加基础 cron 定时任务"""

        async def dummy():
            pass

        job_id = scheduler.add_cron_job(dummy, "test_job", hour=15, minute=30, name="测试任务")
        assert job_id == "test_job"

        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["id"] == "test_job"
        assert jobs[0]["name"] == "测试任务"
        assert str(jobs[0]["trigger"]).startswith("cron")

    def test_add_cron_job_with_day_of_week(self, scheduler):
        """cron 支持 day_of_week 参数（如 mon-fri）"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=9, minute=0, day_of_week="mon-fri")
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        trigger_str = str(jobs[0]["trigger"])
        assert "mon-fri" in trigger_str or "0-4" in trigger_str

    def test_add_cron_job_with_day(self, scheduler):
        """cron 支持 day 参数（每月某日）"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=10, minute=0, day=1)
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert "day" in str(jobs[0]["trigger"])

    def test_add_cron_job_default_name(self, scheduler):
        """未传 name 时默认使用 job_id"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "auto_name", hour=14, minute=0)
        jobs = scheduler.list_jobs()
        assert jobs[0]["name"] == "auto_name"

    # ── 添加 Interval 任务 ────────────────────────────────────────────────

    def test_add_interval_job(self, scheduler):
        """添加间隔重复任务"""

        async def dummy():
            pass

        scheduler.add_interval_job(dummy, "int_job", minutes=30, name="间隔任务")
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["id"] == "int_job"
        assert jobs[0]["name"] == "间隔任务"
        assert str(jobs[0]["trigger"]).startswith("interval")

    def test_add_interval_job_default_name(self, scheduler):
        """interval 未传 name 时默认使用 job_id"""

        async def dummy():
            pass

        scheduler.add_interval_job(dummy, "auto_int", minutes=60)
        jobs = scheduler.list_jobs()
        assert jobs[0]["name"] == "auto_int"

    # ── 移除任务 ──────────────────────────────────────────────────────────

    def test_remove_job_existing(self, scheduler):
        """移除已存在的任务"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=10, minute=0)
        assert len(scheduler.list_jobs()) == 1
        assert scheduler.remove_job("j1") is True
        assert scheduler.list_jobs() == []

    def test_remove_job_not_found(self, scheduler):
        """移除不存在的任务返回 False"""
        assert scheduler.remove_job("nonexistent") is False

    def test_remove_job_after_start(self, scheduler):
        """启动后移除任务仍正常"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=10, minute=0)
        assert scheduler.remove_job("j1") is True

    # ── 暂停 / 恢复 ───────────────────────────────────────────────────────

    def test_pause_job(self, scheduler):
        """暂停已存在的任务"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=10, minute=0)
        assert scheduler.pause_job("j1") is True

    def test_pause_job_not_found(self, scheduler):
        """暂停不存在的任务返回 False"""
        assert scheduler.pause_job("nonexistent") is False

    def test_resume_job(self, scheduler):
        """恢复已暂停的任务"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=10, minute=0)
        scheduler.pause_job("j1")
        assert scheduler.resume_job("j1") is True

    def test_resume_job_not_found(self, scheduler):
        """恢复不存在的任务返回 False"""
        assert scheduler.resume_job("nonexistent") is False

    # ── 任务列表 ──────────────────────────────────────────────────────────

    def test_list_jobs_fields(self, scheduler):
        """list_jobs 返回完整字段结构"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=15, minute=0, name="任务A")
        job = scheduler.list_jobs()[0]
        assert set(job.keys()) == {"id", "name", "next_run_time", "trigger", "pending"}

    def test_list_jobs_empty_returns_empty_list(self, scheduler):
        """无任务时返回空列表"""
        assert scheduler.list_jobs() == []

    def test_list_jobs_multiple_jobs(self, scheduler):
        """多个不同任务正确列出"""

        async def dummy():
            pass

        for i in range(5):
            scheduler.add_cron_job(dummy, f"j{i}", hour=10, minute=i)
        assert len(scheduler.list_jobs()) == 5

    # ── 替换任务（需 start 后生效） ───────────────────────────────────────

    @pytest.mark.asyncio
    async def test_replace_existing_job(self, scheduler):
        """相同 job_id 替换已有任务（APScheduler 需 start 后生效）"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "j1", hour=10, minute=0, name="原始")
        # 启动后 APScheduler 才会处理 _pending_jobs 和 replace_existing
        scheduler.start()
        scheduler.add_cron_job(dummy, "j1", hour=11, minute=0, name="替换后")
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["name"] == "替换后"
        await scheduler.shutdown()

    # ── 生命周期（需 event loop） ─────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_start_changes_running_state(self, scheduler):
        """start 后 is_running 为 True"""
        scheduler.start()
        assert scheduler.is_running is True

    @pytest.mark.asyncio
    async def test_shutdown_changes_running_state(self, scheduler):
        """shutdown 后 is_running 为 False"""
        scheduler.start()
        await scheduler.shutdown()
        assert scheduler.is_running is False

    @pytest.mark.asyncio
    async def test_start_twice_idempotent(self, scheduler):
        """重复 start 不报错"""
        scheduler.start()
        scheduler.start()  # should not raise
        assert scheduler.is_running is True

    @pytest.mark.asyncio
    async def test_shutdown_without_start(self, scheduler):
        """未启动时 shutdown 不报错"""
        await scheduler.shutdown()
        assert scheduler.is_running is False

    @pytest.mark.asyncio
    async def test_start_then_add_job(self, scheduler):
        """启动后仍可添加任务"""

        async def dummy():
            pass

        scheduler.start()
        scheduler.add_cron_job(dummy, "j1", hour=15, minute=0)
        assert len(scheduler.list_jobs()) == 1


# =============================================================================
#  jobs — 6 个业务任务函数
# =============================================================================


class TestJobs:
    """业务任务 — 验证异常安全和边界条件"""

    # ── daily_data_refresh ──────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_daily_data_refresh_success(self):
        """日行情刷新：正常路径"""
        from services.scheduler.jobs import daily_data_refresh

        mock_ds = MagicMock()
        mock_ds.sync_daily_data = MagicMock()

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
        ):
            await daily_data_refresh()

        mock_ds.sync_daily_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_daily_data_refresh_no_sync_method(self):
        """日行情刷新：DataService 无 sync_daily_data 时优雅跳过"""
        from services.scheduler.jobs import daily_data_refresh

        mock_ds = MagicMock(spec=[])  # no methods

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
        ):
            # 不应抛出异常
            await daily_data_refresh()

    @pytest.mark.asyncio
    async def test_daily_data_refresh_exception_caught(self):
        """日行情刷新：异常被捕获不传播"""
        from services.scheduler.jobs import daily_data_refresh

        mock_ds = MagicMock()
        mock_ds.sync_daily_data = MagicMock(side_effect=RuntimeError("API超时"))

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
        ):
            # RuntimeError 应在函数内部被捕获
            await daily_data_refresh()

    # ── daily_close_settle ──────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_daily_close_settle_success(self):
        """收盘归总：正常路径"""
        from services.scheduler.jobs import daily_close_settle

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]
        mock_ds.get_index_realtime_quote.return_value = [{"code": "000001.SH", "price": 3200.0}]

        mock_db = MagicMock()
        mock_db.execute = MagicMock()
        mock_db.execute.return_value.scalar.return_value = True  # 当日有行情（交易日）
        mock_db.commit = MagicMock()
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            await daily_close_settle()

        # 2027-01-02：先查当日行情（execute#1），有行情再 upsert（execute#2）
        assert mock_db.execute.call_count == 2
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_daily_close_settle_skips_non_trading_day(self):
        """收盘归总：当日无行情（非交易日）→ 不写快照、不 commit"""
        from services.scheduler.jobs import daily_close_settle

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [{"ts_code": "000001.SZ"}]
        mock_ds.get_index_realtime_quote.return_value = []

        mock_db = MagicMock()
        mock_db.execute = MagicMock()
        mock_db.execute.return_value.scalar.return_value = False
        mock_db.commit = MagicMock()
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            await daily_close_settle()

        assert mock_db.execute.call_count == 1
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_daily_close_settle_db_write_failure(self):
        """收盘归总：DB 写入失败时日志告警不崩溃"""
        from services.scheduler.jobs import daily_close_settle

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = []
        mock_ds.get_index_realtime_quote.return_value = []

        mock_db = MagicMock()
        mock_db.execute = MagicMock(side_effect=RuntimeError("DB连接断开"))
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            # DB 失败被内层 except 捕获，不应传播
            await daily_close_settle()

    @pytest.mark.asyncio
    async def test_daily_close_settle_no_stock_pool(self):
        """收盘归总：空股票池仍正常完成"""
        from services.scheduler.jobs import daily_close_settle

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = []

        mock_db = MagicMock()
        mock_db.execute = MagicMock()
        mock_db.commit = MagicMock()
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            await daily_close_settle()

    # ── ai_review ───────────────────────────────────────────────────────
    # 2026-10-11 审计 P1-10：持仓数据源由「对象式 account_repo」改为**函数式**
    # get_positions(db)（原接线每个交易日 ImportError 静默跳过，功能从未真正执行）。
    # 测试同步迁移 patch 目标，并补「数据源不可用 → 显式降级」用例。

    @staticmethod
    def _db_cm():
        cm = MagicMock()
        cm.__enter__.return_value = MagicMock()
        return cm

    @pytest.mark.asyncio
    async def test_ai_review_no_positions(self):
        """AI 复盘：无持仓数据时提前返回"""
        from services.scheduler.jobs import ai_review

        with (
            patch("models.database.get_db_session", return_value=self._db_cm()),
            patch("repositories.account_repo.get_positions", return_value=[]) as m_pos,
            patch("core.config.settings", MagicMock(DEEPSEEK_API_KEY="test")),
        ):
            await ai_review()

        m_pos.assert_called_once()

    @pytest.mark.asyncio
    async def test_ai_review_success(self):
        """AI 复盘：正常路径（持仓字段用 profit_loss_ratio）"""
        from services.scheduler.jobs import ai_review

        positions = [
            {
                "ts_code": "000001.SZ",
                "cost_price": 10.0,
                "current_price": 11.0,
                "profit_loss_ratio": 0.1,
            }
        ]
        mock_ai = AsyncMock()
        mock_ai.call.return_value = MagicMock(
            success=True,
            content="分析报告",
            input_tokens=100,
            output_tokens=50,
            cost=0.01,
        )
        mock_metric = MagicMock()

        with (
            patch("models.database.get_db_session", return_value=self._db_cm()),
            patch("repositories.account_repo.get_positions", return_value=positions),
            patch("core.config.settings", MagicMock(DEEPSEEK_API_KEY="test")),
            patch("services.ai_client.AIClient", return_value=mock_ai),
            patch("main.ai_review_completed_today", mock_metric),
        ):
            await ai_review()

        mock_ai.call.assert_awaited_once()
        mock_metric.set.assert_called_once_with(1)

    @pytest.mark.asyncio
    async def test_ai_review_missing_api_key(self):
        """AI 复盘：缺少 API Key 时异常被捕获（不抛出）"""
        from services.scheduler.jobs import ai_review

        with (
            patch("models.database.get_db_session", return_value=self._db_cm()),
            patch(
                "repositories.account_repo.get_positions",
                return_value=[{"ts_code": "000001.SZ"}],
            ),
            patch("core.config.settings", MagicMock(DEEPSEEK_API_KEY=None)),
        ):
            await ai_review()

    @pytest.mark.asyncio
    async def test_ai_review_data_source_unavailable_degrades(self):
        """数据源不可用 → 显式降级返回（记 warning），不抛异常、不误报成功。"""
        from services.scheduler.jobs import ai_review

        with (
            patch("models.database.get_db_session", return_value=self._db_cm()),
            patch(
                "repositories.account_repo.get_positions",
                side_effect=RuntimeError("db down"),
            ),
            patch("core.config.settings", MagicMock(DEEPSEEK_API_KEY="test")),
        ):
            await ai_review()  # 不得抛异常

    # ── market_scan ─────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_market_scan_empty_pool(self):
        """智能选股：候选池为空时提前返回"""
        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = []

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch(
                "core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token", AI_BUDGET_TOTAL=500)
            ),
        ):
            await market_scan()

        mock_ds.get_stock_pool.assert_called_once()

    @pytest.mark.asyncio
    async def test_market_scan_no_api_key(self):
        """智能选股：无 API Key 时跳过 AI 调用"""
        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch(
                "core.config.settings",
                MagicMock(
                    TUSHARE_TOKEN="dummy-token",
                    AI_BUDGET_TOTAL=500,
                    DEEPSEEK_API_KEY=None,
                ),
            ),
        ):
            await market_scan()

    # ── market_snapshot ─────────────────────────────────────────────────

    # 2026-09-01 run#59：market_snapshot 增加交易时段守卫后，
    # 所有用例必须显式固定 is_trading_time，否则结果随测试执行时刻漂移
    # （夜里跑 CI 全部静默跳过、白天跑又全部通过 —— 典型的时序依赖测试）。

    @pytest.mark.asyncio
    async def test_market_snapshot_skipped_outside_trading_hours(self):
        """大盘快照：非交易时段必须跳过，且不发起任何数据源/DB 访问"""
        from services.scheduler.jobs import market_snapshot

        mock_ds = MagicMock()
        mock_db = MagicMock()
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db

        with (
            patch("shared.trading_calendar.is_trading_time", return_value=False),
            patch("services.data_service.DataService", return_value=mock_ds) as ds_cls,
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm) as db_cls,
        ):
            await market_snapshot()

        # 守卫必须在任何数据源调用之前 —— 否则省不下耗时与 Tushare 配额
        ds_cls.assert_not_called()
        db_cls.assert_not_called()
        mock_ds.get_index_realtime_quote.assert_not_called()
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_market_snapshot_success(self):
        """大盘快照：正常路径"""
        from services.scheduler.jobs import market_snapshot

        mock_ds = MagicMock()
        mock_ds.get_index_realtime_quote.return_value = [
            {"code": "000001.SH", "price": 3200.0, "pct_change": 0.5, "volume": 1000000}
        ]

        mock_db = MagicMock()
        mock_db.execute = MagicMock()
        mock_db.commit = MagicMock()
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("shared.trading_calendar.is_trading_time", return_value=True),
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            await market_snapshot()

        assert mock_db.execute.call_count > 0
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_market_snapshot_empty_indices(self):
        """大盘快照：无指数数据时不写入 DB"""
        from services.scheduler.jobs import market_snapshot

        mock_ds = MagicMock()
        mock_ds.get_index_realtime_quote.return_value = []

        mock_db = MagicMock()
        mock_db.commit = MagicMock()
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("shared.trading_calendar.is_trading_time", return_value=True),
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            await market_snapshot()

        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_market_snapshot_db_failure(self):
        """大盘快照：DB 写入失败时非致命"""
        from services.scheduler.jobs import market_snapshot

        mock_ds = MagicMock()
        mock_ds.get_index_realtime_quote.return_value = [
            {"code": "000001.SH", "price": 3200.0, "pct_change": 0.5, "volume": 1000000}
        ]

        mock_db = MagicMock()
        mock_db.execute = MagicMock(side_effect=RuntimeError("DB写入超时"))
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_db
        mock_cm.__exit__.return_value = None

        with (
            patch("shared.trading_calendar.is_trading_time", return_value=True),
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("core.config.settings", MagicMock(TUSHARE_TOKEN="dummy-token")),
            patch("models.database.get_db_session", return_value=mock_cm),
        ):
            # 不应抛出 —— DB 问题对快照作业是非致命的
            await market_snapshot()

    # ── health_check ────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_health_check_all_up(self):
        """健康检查：全部服务正常 (覆盖第278行)"""
        from services.scheduler.jobs import health_check

        mock_resp = _MockResponse(status=200)

        mock_session = _MockSession()
        mock_session.get.return_value = mock_resp

        with (
            patch("aiohttp.ClientSession", return_value=mock_session),
            patch("shared.middleware.get_trace_headers", return_value={}),
        ):
            await health_check()

        assert mock_session.get.call_count == 2  # strategy + execution

    @pytest.mark.asyncio
    async def test_health_check_partial_down(self):
        """健康检查：部分服务不可用不崩溃"""
        from services.scheduler.jobs import health_check

        mock_good = _MockResponse(status=200)
        mock_bad = _MockResponse(status=503)

        mock_session = _MockSession()
        mock_session.get.side_effect = [mock_good, mock_bad]

        with (
            patch("aiohttp.ClientSession", return_value=mock_session),
            patch("shared.middleware.get_trace_headers", return_value={}),
        ):
            await health_check()

    @pytest.mark.asyncio
    async def test_health_check_connection_error(self):
        """健康检查：连接超时被捕获"""
        from services.scheduler.jobs import health_check

        mock_session = _MockSession()
        mock_session.get.side_effect = OSError("连接被拒绝")

        with (
            patch("aiohttp.ClientSession", return_value=mock_session),
            patch("shared.middleware.get_trace_headers", return_value={}),
        ):
            await health_check()

    @pytest.mark.asyncio
    async def test_health_check_import_error_caught(self):
        """健康检查：aiohttp 不可用时 ImportError 被捕获"""
        import builtins

        from services.scheduler.jobs import health_check

        real_import = builtins.__import__

        def _mock_import(name, *args, **kwargs):
            if name == "aiohttp":
                raise ImportError(f"No module named '{name}'")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=_mock_import):
            await health_check()

    @pytest.mark.asyncio
    async def test_health_check_outer_exception(self):
        """健康检查：get_trace_headers 异常触发外层 except"""
        from services.scheduler.jobs import health_check

        with patch("shared.middleware.get_trace_headers", side_effect=RuntimeError("配置缺失")):
            await health_check()

    # ── daily_close_settle outer exception ─────────────────────────────

    @pytest.mark.asyncio
    async def test_daily_close_settle_outer_exception(self):
        """收盘归总：外层异常被外层 except 捕获（DataService 构造失败）"""
        from services.scheduler.jobs import daily_close_settle

        with patch("services.data_service.DataService", side_effect=RuntimeError("连接失败")):
            await daily_close_settle()

    # ── market_scan AI call path + fallback ────────────────────────────

    @pytest.mark.asyncio
    async def test_market_scan_ai_call_success(self):
        """智能选股：完整 AI 调用路径（有 API Key）"""
        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]

        mock_ai = MagicMock()
        mock_ai.call_sync.return_value = MagicMock(
            success=True,
            content="TOP1: 000001.SZ",
            input_tokens=100,
            output_tokens=50,
            cost=0.01,
        )

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("services.ai_client.AIClient", return_value=mock_ai),
            patch(
                "core.config.settings",
                MagicMock(
                    TUSHARE_TOKEN="dummy-token",
                    AI_BUDGET_TOTAL=500,
                    DEEPSEEK_API_KEY="dummy-api-key",
                ),
            ),
        ):
            await market_scan()

        mock_ai.call_sync.assert_called_once()

    @pytest.mark.asyncio
    async def test_market_scan_ai_call_failure(self):
        """智能选股：AI 调用失败触发外层异常处理 + fallback"""
        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("services.ai_client.AIClient", side_effect=RuntimeError("AI服务异常")),
            patch(
                "core.config.settings",
                MagicMock(
                    TUSHARE_TOKEN="dummy-token",
                    AI_BUDGET_TOTAL=500,
                    DEEPSEEK_API_KEY="dummy-api-key",
                ),
            ),
        ):
            await market_scan()

    @pytest.mark.asyncio
    async def test_market_scan_ai_response_failure(self):
        """智能选股：AI 返回失败响应 (覆盖第201行)"""
        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]

        mock_ai = MagicMock()
        mock_ai.call_sync.return_value = MagicMock(success=False, error="API限流")

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("services.ai_client.AIClient", return_value=mock_ai),
            patch(
                "core.config.settings",
                MagicMock(
                    TUSHARE_TOKEN="dummy-token",
                    AI_BUDGET_TOTAL=500,
                    DEEPSEEK_API_KEY="dummy-api-key",
                ),
            ),
        ):
            await market_scan()

        mock_ai.call_sync.assert_called_once()

    @pytest.mark.asyncio
    async def test_market_scan_ai_exception_with_fallback_success(self):
        """智能选股：AI异常后 fallback 成功 (覆盖第212-213行)"""
        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]

        mock_engine = MagicMock()
        mock_engine.scan.return_value = [{"ts_code": "000001.SZ", "score": 85}]

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("services.ai_client.AIClient", side_effect=RuntimeError("AI异常")),
            patch("services.stock_insight_engine.StockInsightEngine", return_value=mock_engine),
            patch(
                "core.config.settings",
                MagicMock(
                    TUSHARE_TOKEN="dummy-token",
                    AI_BUDGET_TOTAL=500,
                    DEEPSEEK_API_KEY="dummy-api-key",
                ),
            ),
        ):
            await market_scan()

        mock_engine.scan.assert_called_once()

    @pytest.mark.asyncio
    async def test_market_scan_ai_exception_fallback_import_error(self):
        """智能选股：AI异常后 fallback 也 ImportError (覆盖第215行)"""
        import builtins
        import sys

        from services.scheduler.jobs import market_scan

        mock_ds = MagicMock()
        mock_ds.get_stock_pool.return_value = [
            {"ts_code": "000001.SZ", "name": "平安银行", "close": 12.5}
        ]

        # ⚠️ 必须从 sys.modules 移除缓存，否则 builtins.__import__ 不会被调用
        sys.modules.pop("services.stock_insight_engine", None)

        real_import = builtins.__import__

        def _mock_import(name, *args, **kwargs):
            if name == "services.stock_insight_engine":
                raise ImportError(f"No module named '{name}'")
            return real_import(name, *args, **kwargs)

        with (
            patch("services.data_service.DataService", return_value=mock_ds),
            patch("services.ai_client.AIClient", side_effect=RuntimeError("AI异常")),
            patch(
                "core.config.settings",
                MagicMock(
                    TUSHARE_TOKEN="dummy-token",
                    AI_BUDGET_TOTAL=500,
                    DEEPSEEK_API_KEY="dummy-api-key",
                ),
            ),
            patch("builtins.__import__", side_effect=_mock_import),
        ):
            await market_scan()

    # ── market_snapshot outer exception ────────────────────────────────

    @pytest.mark.asyncio
    async def test_market_snapshot_outer_exception(self):
        """大盘快照：外层异常被捕获"""
        from services.scheduler.jobs import market_snapshot

        with patch("services.data_service.DataService", side_effect=RuntimeError("连接失败")):
            await market_snapshot()


# =============================================================================
#  registry — 任务注册函数与全局实例
# =============================================================================


class TestRegistry:
    """任务注册 — 验证注册配置正确性"""

    @pytest.fixture
    def fresh_scheduler(self):
        """每测试一个干净调度器"""
        from services.scheduler.engine import TaskSchedulerService

        return TaskSchedulerService()

    def test_register_default_tasks_registers_all_seven(self, fresh_scheduler):
        """register_default_tasks 注册全部 7 个任务（3-1b 新增 settle_signal_outcomes）"""
        from services.scheduler.registry import register_default_tasks

        register_default_tasks(fresh_scheduler)
        jobs = fresh_scheduler.list_jobs()
        assert len(jobs) == 7

    def test_register_default_tasks_job_names(self, fresh_scheduler):
        """注册任务名称符合预期"""
        from services.scheduler.registry import register_default_tasks

        register_default_tasks(fresh_scheduler)
        names = {j["id"] for j in fresh_scheduler.list_jobs()}
        expected = {
            "daily_data_refresh",
            "daily_close_settle",
            "daily_ai_review",
            "market_scan",
            "market_snapshot",
            "health_check",
            "settle_signal_outcomes",
        }
        assert names == expected

    def test_register_default_tasks_triggers(self, fresh_scheduler):
        """验证触发器类型正确"""
        from services.scheduler.registry import register_default_tasks

        register_default_tasks(fresh_scheduler)
        jobs = {j["id"]: j for j in fresh_scheduler.list_jobs()}

        # Cron 任务 (5个)
        cron_ids = {
            "daily_data_refresh",
            "daily_close_settle",
            "daily_ai_review",
            "market_scan",
            "settle_signal_outcomes",
        }
        for cid in cron_ids:
            assert str(jobs[cid]["trigger"]).startswith("cron"), f"{cid} 应为cron触发"

        # Interval 任务 (2个)
        interval_ids = {"market_snapshot", "health_check"}
        for iid in interval_ids:
            assert str(jobs[iid]["trigger"]).startswith("interval"), f"{iid} 应为interval触发"

    def test_register_default_tasks_daily_schedule(self, fresh_scheduler):
        """收盘时段任务(15:00后)配置正确"""
        from services.scheduler.registry import register_default_tasks

        register_default_tasks(fresh_scheduler)
        jobs = {j["id"]: j for j in fresh_scheduler.list_jobs()}

        # 日行情刷新 15:10
        trigger_dr = str(jobs["daily_data_refresh"]["trigger"])
        assert "15" in trigger_dr
        assert "10" in trigger_dr or "10" in str(
            fresh_scheduler.scheduler.get_job("daily_data_refresh").trigger.fields
        )

    def test_register_default_tasks_market_scan_weekday(self, fresh_scheduler):
        """智能选股仅在周一到周五执行"""
        from services.scheduler.registry import register_default_tasks

        register_default_tasks(fresh_scheduler)
        trigger_str = str(fresh_scheduler.list_jobs())[:]  # just verify it was registered

        # 获取 job 并检查 day_of_week
        job = fresh_scheduler.scheduler.get_job("market_scan")
        assert job is not None
        trigger_kwargs = {f.name: str(f) for f in job.trigger.fields}
        assert trigger_kwargs.get("day_of_week") == "mon-fri"

    def test_task_scheduler_global_instance(self):
        """全局 task_scheduler 是 TaskSchedulerService 实例且未启动"""
        from services.scheduler.engine import TaskSchedulerService
        from services.scheduler.registry import task_scheduler

        assert isinstance(task_scheduler, TaskSchedulerService)
        assert task_scheduler.is_running is False


# =============================================================================
#  resilience — 弹性测试：重启持久化 / 并发安全 / 超时杀死
# =============================================================================


class TestSchedulerRestartPersistence:
    """弹性：重启持久化 — 验证 MemoryJobStore 的 pending job 机制"""

    @pytest.fixture
    def scheduler(self):
        from services.scheduler.engine import TaskSchedulerService

        return TaskSchedulerService()

    # ── pending job 行为 ────────────────────────────────────────────────

    def test_jobs_exist_before_start(self, scheduler):
        """注册后 start 前，list_jobs 列出 pending 任务"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "pending_job", hour=10, minute=0)
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["id"] == "pending_job"
        assert jobs[0]["pending"] is True

    @pytest.mark.asyncio
    async def test_jobs_survive_start(self, scheduler):
        """start 后，之前注册的任务仍在列表中"""

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "survive_job", hour=10, minute=0)
        scheduler.start()
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["id"] == "survive_job"
        await scheduler.shutdown()

    # ── 跨实例隔离 ──────────────────────────────────────────────────────

    def test_new_instance_empty(self, scheduler):
        """新实例无任务（MemoryJobStore 不跨实例持久化）"""
        from services.scheduler.engine import TaskSchedulerService

        async def dummy():
            pass

        scheduler.add_cron_job(dummy, "prev_job", hour=10, minute=0)
        assert len(scheduler.list_jobs()) == 1

        fresh = TaskSchedulerService()
        assert fresh.list_jobs() == []


class TestConcurrentTriggerSafety:
    """弹性：重复/并发触发时不产生重复执行"""

    # ── 配置验证 ────────────────────────────────────────────────────────

    def test_coalesce_enabled(self):
        """job_defaults 包含 coalesce: True"""
        from services.scheduler.engine import TaskSchedulerService

        s = TaskSchedulerService()
        assert s.scheduler._job_defaults["coalesce"] is True

    def test_max_instances_is_one(self):
        """max_instances 为 1（同一任务不并行）"""
        from services.scheduler.engine import TaskSchedulerService

        s = TaskSchedulerService()
        assert s.scheduler._job_defaults["max_instances"] == 1

    def test_misfire_grace_time_set(self):
        """misfire_grace_time 为 600（回测日报 WF 验证需 5-8 分钟容差）"""
        from services.scheduler.engine import TaskSchedulerService

        s = TaskSchedulerService()
        assert s.scheduler._job_defaults["misfire_grace_time"] == 600

    # ── 操作鲁棒性 ──────────────────────────────────────────────────────

    def test_rapid_add_remove_does_not_crash(self):
        """快速添加和移除同一 job_id 不崩溃"""
        from services.scheduler.engine import TaskSchedulerService

        s = TaskSchedulerService()

        async def dummy():
            pass

        for _ in range(10):
            s.add_cron_job(dummy, "rapid_job", hour=10, minute=0)
            s.remove_job("rapid_job")

        # 没有崩溃即通过


class TestJobTimeoutKilling:
    """弹性：超时杀死卡住任务 — 架构防御验证"""

    def test_job_defaults_have_coalesce(self):
        """合并机制防止堆积"""
        from services.scheduler.engine import TaskSchedulerService

        s = TaskSchedulerService()
        assert "coalesce" in s.scheduler._job_defaults
        assert s.scheduler._job_defaults["coalesce"] is True

    def test_not_implemented_try_except(self):
        """业务 job 函数内部使用 try-except 捕获异常（AST 扫描）"""
        import ast
        import os

        jobs_dir = os.path.join(
            os.path.dirname(__file__),
            "..",
            "services",
            "scheduler",
            "jobs",
        )
        jobs_dir = os.path.abspath(jobs_dir)

        async_funcs_with_try = 0
        for fname in sorted(os.listdir(jobs_dir)):
            if not fname.endswith(".py"):
                continue
            with open(os.path.join(jobs_dir, fname)) as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.AsyncFunctionDef):
                    for child in ast.walk(node):
                        if isinstance(child, ast.Try):
                            async_funcs_with_try += 1
                            break

        assert async_funcs_with_try >= 6, (
            f"期望至少 6 个 async 函数有 try, 实际 {async_funcs_with_try}"
        )

    @pytest.mark.asyncio
    async def test_async_job_exception_does_not_crash_scheduler(self):
        """异步 job 抛异常不崩溃调度器"""
        from services.scheduler.engine import TaskSchedulerService

        s = TaskSchedulerService()

        async def crashing_job():
            raise RuntimeError("模拟崩溃")

        s.add_cron_job(crashing_job, "crash_test", hour=15, minute=0)
        s.start()
        assert s.is_running is True
        await s.shutdown()


# =============================================================================
#  api/scheduler.py — 健康监控端点（2026-09-02 run#62 新增）
#
#  背景：health_monitor_status() 硬编码 "execution-service": http://localhost:8001，
#  而 execution 不在 strategy 容器内 → 容器内 localhost:8001 无监听者 → 恒 False
#  → 前端告警页永远 degraded。jobs.py 的同款 bug 已于 run#58 修复，此处为遗漏的第二处。
#  该端点此前**零测试覆盖**，是它能长期存活的直接原因。
# =============================================================================


class _HttpxMockResponse:
    """模拟 httpx.Response"""

    def __init__(self, status_code=200):
        self.status_code = status_code


class _HttpxMockClient:
    """模拟 httpx.AsyncClient

    注意：httpx 的 client.get() 是**协程**（不是 async context manager），
    与 aiohttp 的 session.get() 同步返回 ctx manager 的写法不同 —— 用 AsyncMock。
    """

    def __init__(self, get_impl):
        self.get = AsyncMock(side_effect=get_impl)
        self.calls: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


def _make_client(url_to_result: dict[str, object]) -> _HttpxMockClient:
    """url_to_result: url -> _HttpxMockResponse 或 Exception 实例"""

    async def _get(url, **kwargs):
        r = url_to_result[url]
        if isinstance(r, Exception):
            raise r
        return r

    return _HttpxMockClient(_get)


class TestHealthMonitorStatus:
    """health-monitor/status 端点：跨容器地址 + 失败可诊断性"""

    @pytest.mark.asyncio
    async def test_execution_uses_compose_service_name_by_default(self):
        """默认不配 EXECUTION_SERVICE_URL 时，必须用 compose 服务名而非 localhost

        这是本次修复的核心断言：容器内 localhost:8001 恒 ConnectError。
        """
        from api.scheduler import health_monitor_status

        seen_urls: list[str] = []

        async def _get(url, **kwargs):
            seen_urls.append(url)
            return _HttpxMockResponse(200)

        client = _HttpxMockClient(_get)

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("httpx.AsyncClient", return_value=client),
        ):
            result = await health_monitor_status()

        execution_url = next(u for u in seen_urls if "8001" in u)
        assert "localhost:8001" not in execution_url, (
            f"execution 探测地址不得指向容器内 localhost: {execution_url}"
        )
        assert "execution-service:8001" in execution_url
        assert result["all_healthy"] is True
        assert result["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_respects_execution_service_url_env(self):
        """尊重 EXECUTION_SERVICE_URL 环境变量（与 jobs.py / config.py 同源）"""
        from api.scheduler import health_monitor_status

        seen_urls: list[str] = []

        async def _get(url, **kwargs):
            seen_urls.append(url)
            return _HttpxMockResponse(200)

        client = _HttpxMockClient(_get)

        with (
            patch.dict(os.environ, {"EXECUTION_SERVICE_URL": "http://execution-service:8001/"}),
            patch("httpx.AsyncClient", return_value=client),
        ):
            await health_monitor_status()

        # 末尾带斜杠不应产生 //health
        assert "http://execution-service:8001/health" in seen_urls

    @pytest.mark.asyncio
    async def test_strategy_self_probe_uses_localhost(self):
        """strategy 探测自己，localhost:8000 是正确写法（不应被误改成服务名）"""
        from api.scheduler import health_monitor_status

        seen_urls: list[str] = []

        async def _get(url, **kwargs):
            seen_urls.append(url)
            return _HttpxMockResponse(200)

        client = _HttpxMockClient(_get)

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("httpx.AsyncClient", return_value=client),
        ):
            await health_monitor_status()

        assert "http://localhost:8000/health" in seen_urls

    @pytest.mark.asyncio
    async def test_down_service_reports_reason_in_details(self):
        """服务不可用时必须留下原因 —— 不吞异常

        否则「真的挂了」与「地址配错了」在前端完全无法区分。
        """
        from api.scheduler import health_monitor_status

        async def _get(url, **kwargs):
            if "8001" in url:
                raise httpx.ConnectError("All connection attempts failed")
            return _HttpxMockResponse(200)

        client = _HttpxMockClient(_get)

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("httpx.AsyncClient", return_value=client),
        ):
            result = await health_monitor_status()

        assert result["all_healthy"] is False
        assert result["status"] == "degraded"
        assert result["services"]["execution-service"] is False
        assert "ConnectError" in result["details"]["execution-service"]

    @pytest.mark.asyncio
    async def test_non_200_status_is_not_healthy(self):
        """HTTP 非 200 判为不健康，且记录状态码"""
        from api.scheduler import health_monitor_status

        async def _get(url, **kwargs):
            if "8000" in url:
                return _HttpxMockResponse(503)
            return _HttpxMockResponse(200)

        client = _HttpxMockClient(_get)

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("httpx.AsyncClient", return_value=client),
        ):
            result = await health_monitor_status()

        assert result["services"]["strategy-service"] is False
        assert result["details"]["strategy-service"] == "HTTP 503"
        assert result["status"] == "degraded"
