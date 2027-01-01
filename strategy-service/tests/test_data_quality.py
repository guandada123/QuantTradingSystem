"""
测试数据质量监控服务
Cover services/data_quality.py 核心逻辑分支。

关键挑战：
1. prometheus_client 使用全局注册表 → 必须 mock 避免重复注册
2. akshare 是函数内 `import akshare as ak` → 通过 sys.modules mock
3. datetime.now() / date.today() → 替换模块级引用
"""

import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# 在 import 被测试模块前 mock prometheus_client，避免全局注册冲突
mprom = MagicMock()
mprom.Gauge = MagicMock(return_value=MagicMock())
mprom.Counter = MagicMock(return_value=MagicMock())
mprom.Histogram = MagicMock(return_value=MagicMock())

with patch.dict("sys.modules", {"prometheus_client": mprom}):
    from services.data_quality import DataQualityMonitor, DataQualityRule, _Probe

# 探针状态别名，测试里写起来更紧凑
_Probe_OK = _Probe.OK
_Probe_EMPTY = _Probe.EMPTY
_Probe_ERROR = _Probe.ERROR
_Probe_UNMAPPED = _Probe.UNMAPPED


# ============================================================
# DataQualityRule
# ============================================================


class TestDataQualityRule:
    """测试 DataQualityRule dataclass"""

    def test_default_values(self):
        """默认值正确 (line 40-45)"""
        rule = DataQualityRule(name="test", source="test_source")
        assert rule.name == "test"
        assert rule.source == "test_source"
        assert rule.max_freshness_minutes == 30
        assert rule.check_weekend is False
        assert rule.check_gaps is True
        assert rule.check_anomalies is True

    def test_custom_values(self):
        """自定义值正确"""
        rule = DataQualityRule(
            name="custom",
            source="cs",
            max_freshness_minutes=60,
            check_weekend=True,
            check_gaps=False,
            check_anomalies=False,
        )
        assert rule.max_freshness_minutes == 60
        assert rule.check_weekend is True


# ============================================================
# DataQualityMonitor — 基础段
# ============================================================


class TestDataQualityMonitorInit:
    """测试 __init__()"""

    def test_default_rules(self):
        """默认初始化包含5条规则 (line 53-62)"""
        monitor = DataQualityMonitor()
        assert len(monitor.rules) == 5
        assert monitor.rules[0].name == "每日行情"
        assert monitor.rules[0].source == "daily_quote"
        assert monitor.rules[0].max_freshness_minutes == 24 * 60
        assert monitor.last_check_time is None
        # __init__ 会给每条规则播种一个当前时间戳，避免服务刚启动时
        # 所有数据源都被判为"从未更新"而集体扣分（源码有显式注释）
        assert set(monitor.last_update) == {r.source for r in monitor.rules}


class TestIsTradingDay:
    """测试 is_trading_day()"""

    def test_weekday(self):
        """周四 → True (line 68-69)"""
        monitor = DataQualityMonitor()
        monitor._today = lambda: dt.date(2026, 6, 18)  # Thursday
        assert monitor.is_trading_day() is True

    def test_weekend(self):
        """周六 → False (line 67-68)"""
        monitor = DataQualityMonitor()
        monitor._today = lambda: dt.date(2026, 6, 20)  # Saturday
        assert monitor.is_trading_day() is False

    def test_holiday_is_not_trading_day(self):
        """法定节假日 → False（2026-10-11 审计 P1-9：此前被误判为交易日）。"""
        monitor = DataQualityMonitor()
        monitor._today = lambda: dt.date(2026, 10, 1)  # 国庆，周四
        assert monitor.is_trading_day() is False

    def test_uncovered_year_falls_back_open(self):
        """休市表未覆盖的年份 → fail-open（按 weekday），不误判休市。"""
        monitor = DataQualityMonitor()
        monitor._today = lambda: dt.date(
            2028, 10, 2
        )  # 周一，表只覆盖到 2027（2027 起已扩为 2026-2027）
        assert monitor.is_trading_day() is True


class TestIsTradingHours:
    """测试 is_trading_hours()

    ⚠️ 2026-09-02 修正：_now() 在容器内返回 **UTC** naive 时间（TZ=UTC），
    而 A股时段是北京时间口径。旧断言把 _now() 当北京墙钟用（10:30→True），
    等于把「UTC 10:30」误判成「北京 10:30」—— 在偏移 8 小时。修正后一律
    显式写 UTC 时刻并换算：北京 10:30 = UTC 02:30。
    """

    def test_during_hours(self):
        """北京 10:30（UTC 02:30，周四）→ True"""
        monitor = DataQualityMonitor()
        monitor._now = lambda: dt.datetime(2026, 6, 18, 2, 30)
        assert monitor.is_trading_hours() is True

    def test_before_open(self):
        """北京 08:59（UTC 00:59）→ False"""
        monitor = DataQualityMonitor()
        monitor._now = lambda: dt.datetime(2026, 6, 18, 0, 59)
        assert monitor.is_trading_hours() is False

    def test_after_close(self):
        """北京 15:40（UTC 07:40）→ False

        注意：交易日历午盘刻意放宽到 15:35（收盘后还要采一次收尾快照），
        所以 15:01 仍算盘中 —— 别按"15:00 收盘"想当然。
        """
        monitor = DataQualityMonitor()
        monitor._now = lambda: dt.datetime(2026, 6, 18, 7, 40)
        assert monitor.is_trading_hours() is False

    def test_closing_buffer_counts_as_trading(self):
        """北京 15:20（UTC 07:20）仍在收尾窗口内 → True"""
        monitor = DataQualityMonitor()
        monitor._now = lambda: dt.datetime(2026, 6, 18, 7, 20)
        assert monitor.is_trading_hours() is True

    def test_lunch_break(self):
        """北京 12:00 午休（UTC 04:00）→ False"""
        monitor = DataQualityMonitor()
        monitor._now = lambda: dt.datetime(2026, 6, 18, 4, 0)
        assert monitor.is_trading_hours() is False

    def test_utc_clock_is_not_beijing_clock(self):
        """回归：UTC 10:30 是北京 18:30，已收盘 → 不得判为盘中"""
        monitor = DataQualityMonitor()
        monitor._now = lambda: dt.datetime(2026, 6, 18, 10, 30)
        assert monitor.is_trading_hours() is False


class TestMarkUpdate:
    """测试 mark_update()"""

    def test_sets_last_update(self):
        """标记更新 → last_update 记录时间 (line 78-80)"""
        monitor = DataQualityMonitor()
        monitor.mark_update("daily_quote")
        assert "daily_quote" in monitor.last_update
        assert isinstance(monitor.last_update["daily_quote"], dt.datetime)

    def test_sets_freshness_gauge_zero(self):
        """更新标记 → freshness 指标设为0 (line 80)"""
        monitor = DataQualityMonitor()
        monitor.mark_update("daily_quote")
        mprom.Gauge.return_value.labels.assert_called_with(data_source="daily_quote")
        mprom.Gauge.return_value.labels.return_value.set.assert_called_with(0)


# ============================================================
# check_data_source_online
# ============================================================
# 源码使用 `import akshare as ak` 局部导入，通过 mock sys.modules 拦截


class TestCheckDataSourceOnline:
    """测试 check_data_source_online()"""

    @pytest.mark.asyncio
    async def test_akshare_online(self):
        """akshare 在线 → 返回 True (line 87-90)"""
        monitor = DataQualityMonitor()
        mock_ak = MagicMock()
        mock_df = MagicMock()
        mock_df.__len__.return_value = 5
        # 源码探活接口已随 akshare 1.20.44 更名：stock_zh_index_daily → index_zh_daily_sina（原 stock_zh_index_spot_em 时代）
        mock_ak.index_zh_daily_sina.return_value = mock_df

        with patch.dict("sys.modules", {"akshare": mock_ak}):
            result = await monitor.check_data_source_online("akshare")
        assert result is True

    @pytest.mark.asyncio
    async def test_akshare_offline(self):
        """akshare 返回空数据 → 返回 False (line 90, 96-97)"""
        monitor = DataQualityMonitor()
        mock_ak = MagicMock()
        mock_df = MagicMock()
        mock_df.__len__.return_value = 0
        mock_ak.index_zh_daily_sina.return_value = mock_df

        with patch.dict("sys.modules", {"akshare": mock_ak}):
            result = await monitor.check_data_source_online("akshare")
        assert result is False

    @pytest.mark.asyncio
    async def test_akshare_exception(self):
        """akshare 抛异常 → 返回 False (line 98-101)"""
        monitor = DataQualityMonitor()
        mock_ak = MagicMock()
        mock_ak.index_zh_daily_sina.side_effect = Exception("network error")

        with patch.dict("sys.modules", {"akshare": mock_ak}):
            result = await monitor.check_data_source_online("akshare")
        assert result is False

    @pytest.mark.asyncio
    async def test_tushare_always_online(self):
        """tushare 不测试连接 → 返回 True (line 91-92)"""
        monitor = DataQualityMonitor()
        mock_ak = MagicMock()
        with patch.dict("sys.modules", {"akshare": mock_ak}):
            result = await monitor.check_data_source_online("tushare")
        assert result is True

    @pytest.mark.asyncio
    async def test_unknown_source(self):
        """未知源 → 返回 True (line 93-94)"""
        monitor = DataQualityMonitor()
        mock_ak = MagicMock()
        with patch.dict("sys.modules", {"akshare": mock_ak}):
            result = await monitor.check_data_source_online("unknown_source")
        assert result is True

    @pytest.mark.asyncio
    async def test_online_sets_gauge(self):
        """在线状态更新 gauge (line 96)"""
        monitor = DataQualityMonitor()
        mock_ak = MagicMock()
        mock_df = MagicMock()
        mock_df.__len__.return_value = 3
        mock_ak.index_zh_spot_em.return_value = mock_df

        labels_call_count_before = len(mprom.Gauge.return_value.labels.call_args_list)

        with patch.dict("sys.modules", {"akshare": mock_ak}):
            await monitor.check_data_source_online("akshare")

        assert len(mprom.Gauge.return_value.labels.call_args_list) > labels_call_count_before

    @pytest.mark.asyncio
    async def test_slow_probe_does_not_block_event_loop(self):
        """回归（2026-11-25 误报根因）：同步阻塞的探活必须在线程池里跑。

        旧实现直接在事件循环里调 `ak.index_zh_daily_sina`（旧名 stock_zh_index_daily），sina 不可达时整条
        FastAPI 事件循环被挂住（实测 78s 零日志），`/health` 无法响应 → 健康探针
        两次 10s 超时 → 误报「🚨 服务宕机: strategy-service」。

        判据：探活阻塞 1s 期间，另起的 0.1s 心跳必须已经跑完（旧实现下心跳要等
        阻塞结束才被调度 → 心跳未完成即被判失败）。
        """
        import asyncio
        import time

        monitor = DataQualityMonitor()
        heartbeat_done = asyncio.Event()

        def _slow_call(symbol):  # noqa: ARG001 - 打桩签名对齐
            time.sleep(1.0)
            df = MagicMock()
            df.__len__.return_value = 5
            return df

        async def heartbeat():
            await asyncio.sleep(0.1)
            heartbeat_done.set()

        mock_ak = MagicMock()
        mock_ak.index_zh_daily_sina.side_effect = _slow_call

        with patch.dict("sys.modules", {"akshare": mock_ak}):
            hb = asyncio.create_task(heartbeat())
            result = await monitor.check_data_source_online("akshare")
            loop_starved = not heartbeat_done.is_set()
            await hb

        assert result is True
        assert loop_starved is False, "探活期间事件循环被阻塞（心跳未推进）"

    @pytest.mark.asyncio
    async def test_probe_timeout_counts_as_offline(self, monkeypatch):
        """探活挂死时按超时判离线，不得让整拍检查无限等下去。"""
        import time

        # 两条导入路径（/Users/... 与 /Volumes/... 软链）会把同名模块加载成两个对象，
        # monkeypatch.setattr(模块, ...) 可能改不到函数实际使用的全局名 —— 直接改函数
        # 自己的 __globals__ 字典，与模块身份无关。
        monkeypatch.setitem(
            DataQualityMonitor.check_data_source_online.__globals__,
            "DATA_SOURCE_PROBE_TIMEOUT",
            0.2,
        )
        monitor = DataQualityMonitor()

        def _hang(symbol):  # noqa: ARG001 - 打桩签名对齐
            time.sleep(1.5)
            df = MagicMock()
            df.__len__.return_value = 5
            return df

        mock_ak = MagicMock()
        mock_ak.index_zh_daily_sina.side_effect = _hang

        with patch.dict("sys.modules", {"akshare": mock_ak}):
            result = await monitor.check_data_source_online("akshare")

        assert result is False


# ============================================================
# check_freshness
# ============================================================


class TestCheckFreshness:
    """测试 check_freshness()"""

    @pytest.mark.asyncio
    async def test_no_last_update(self):
        """从未更新 → 返回 (False, inf) (line 106-108)"""
        monitor = DataQualityMonitor()
        rule = DataQualityRule(name="test", source="test_source")
        ok, delay = await monitor.check_freshness(rule)
        assert ok is False
        assert delay == float("inf")

    @pytest.mark.asyncio
    async def test_fresh(self):
        """在新鲜度窗口内 → 返回 (True, delay) (line 110-121)"""
        now = dt.datetime(2026, 6, 18, 10, 0, 0)
        monitor = DataQualityMonitor()
        monitor._now = lambda: now
        monitor._today = lambda: now.date()

        monitor.last_update["test_source"] = now - dt.timedelta(seconds=60)
        rule = DataQualityRule(name="test", source="test_source", max_freshness_minutes=5)
        ok, delay = await monitor.check_freshness(rule)
        assert ok is True
        assert delay == pytest.approx(60.0)

    @pytest.mark.asyncio
    async def test_stale(self):
        """超时未更新 → 返回 (False, delay) (line 117-118)"""
        now = dt.datetime(2026, 6, 18, 10, 0, 0)
        monitor = DataQualityMonitor()
        monitor._now = lambda: now
        monitor._today = lambda: now.date()

        monitor.last_update["test_source"] = now - dt.timedelta(minutes=10)
        rule = DataQualityRule(name="test", source="test_source", max_freshness_minutes=5)
        ok, delay = await monitor.check_freshness(rule)
        assert ok is False
        assert delay == pytest.approx(600.0)

    @pytest.mark.asyncio
    async def test_skip_non_trading_day(self):
        """非交易日 + check_weekend=False → 跳过检查 (line 114-115)"""
        now = dt.datetime(2026, 6, 20, 10, 0, 0)  # Saturday
        monitor = DataQualityMonitor()
        monitor._now = lambda: now
        monitor._today = lambda: now.date()

        monitor.last_update["test_source"] = now - dt.timedelta(hours=24)
        rule = DataQualityRule(
            name="test",
            source="test_source",
            max_freshness_minutes=5,
            check_weekend=False,
        )
        ok, delay = await monitor.check_freshness(rule)
        assert ok is True  # 跳过检查，返回成功


# ============================================================
# check_gaps
# ============================================================


class TestCheckGaps:
    """测试 check_gaps()"""

    @pytest.mark.asyncio
    async def test_less_than_two(self):
        """少于2个时间戳 → 0 间隔 (line 125-126)"""
        monitor = DataQualityMonitor()
        assert await monitor.check_gaps("src", "sym", [dt.datetime(2026, 1, 1)]) == 0
        assert await monitor.check_gaps("src", "sym", []) == 0

    @pytest.mark.asyncio
    async def test_no_gaps(self):
        """连续数据 → 无间隔 (line 129-134)"""
        monitor = DataQualityMonitor()
        timestamps = [dt.datetime(2026, 1, 1, 10, 0, i) for i in range(5)]
        gaps = await monitor.check_gaps("src", "sym", timestamps)
        assert gaps == 0

    @pytest.mark.asyncio
    async def test_with_gaps(self):
        """存在时间间隔超过3分钟 → 计为缺失 (line 133-134)"""
        monitor = DataQualityMonitor()
        timestamps = [
            dt.datetime(2026, 1, 1, 10, 0, 0),
            dt.datetime(2026, 1, 1, 10, 1, 0),
            dt.datetime(2026, 1, 1, 10, 5, 0),  # +4min > 3min → gap
            dt.datetime(2026, 1, 1, 10, 6, 0),
        ]
        gaps = await monitor.check_gaps("src", "sym", timestamps)
        assert gaps == 1

    @pytest.mark.asyncio
    async def test_gap_count_gauge_set(self):
        """gap 数量更新到 gauge (line 136)"""
        monitor = DataQualityMonitor()
        timestamps = [
            dt.datetime(2026, 1, 1, 10, 0, 0),
            dt.datetime(2026, 1, 1, 10, 5, 0),  # +5min → gap
        ]
        await monitor.check_gaps("src", "sym", timestamps)
        mprom.Gauge.return_value.labels.assert_any_call(data_source="src", symbol="sym")


# ============================================================
# check_anomalies
# ============================================================


class TestCheckAnomalies:
    """测试 check_anomalies()"""

    @pytest.mark.asyncio
    async def test_less_than_ten_values(self):
        """少于10个数据点 → 0 (line 143-144)"""
        monitor = DataQualityMonitor()
        assert await monitor.check_anomalies("src", [100.0] * 5) == 0

    @pytest.mark.asyncio
    async def test_no_anomalies(self):
        """正常值 → 0 异常 (line 143-168)"""
        monitor = DataQualityMonitor()
        values = [100.0 + i for i in range(50)]
        anomalies = await monitor.check_anomalies("src", values)
        assert anomalies == 0

    @pytest.mark.asyncio
    async def test_zscore_anomaly(self):
        """Z-score 超出阈值 → 检测为异常 (line 155-159)"""
        monitor = DataQualityMonitor()
        values = [100.0] * 20 + [500.0] + [100.0] * 20
        anomalies = await monitor.check_anomalies("src", values)
        assert anomalies >= 1

    @pytest.mark.asyncio
    async def test_negative_price(self):
        """负价格 → 记录为异常 (line 162-165)"""
        monitor = DataQualityMonitor()
        values = [100.0] * 20 + [-50.0]
        anomalies = await monitor.check_anomalies("src", values)
        assert anomalies >= 1
        mprom.Counter.return_value.labels.assert_any_call(
            data_source="src", anomaly_type="negative_price"
        )

    @pytest.mark.asyncio
    async def test_extreme_value(self):
        """超大价格 → 记录为异常 (line 166-168)"""
        monitor = DataQualityMonitor()
        values = [100.0] * 20 + [1000000.0]
        anomalies = await monitor.check_anomalies("src", values)
        assert anomalies >= 1
        mprom.Counter.return_value.labels.assert_any_call(
            data_source="src", anomaly_type="extreme_value"
        )

    @pytest.mark.asyncio
    async def test_zero_stdev(self):
        """标准差为0 → 返回0 (line 151-152)"""
        monitor = DataQualityMonitor()
        values = [100.0] * 20
        anomalies = await monitor.check_anomalies("src", values)
        assert anomalies == 0


# ============================================================
# run_check — 集成
# ============================================================


class TestRunCheck:
    """测试 run_check() 集成"""

    @pytest.mark.asyncio
    async def test_run_check_basic(self):
        """完整运行一次检查 (line 172-222)"""
        monitor = DataQualityMonitor()

        monitor.check_data_source_online = AsyncMock(return_value=True)
        monitor.check_freshness = AsyncMock(return_value=(True, 30.0))
        monitor.is_trading_day = MagicMock(return_value=True)
        monitor.is_trading_hours = MagicMock(return_value=True)

        results = await monitor.run_check()

        assert "timestamp" in results
        assert "trading_day" in results
        assert "checks" in results
        assert "overall_score" in results
        assert len(results["checks"]) == 2 + 5 + 1  # 2 source + 5 rules + 1 日级横截面
        assert 0 <= results["overall_score"] <= 100
        assert monitor.last_check_time is not None

    @pytest.mark.asyncio
    async def test_source_offline_score_reduction(self):
        """数据源离线 → 扣分 (line 193-194)"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=False)
        monitor.check_freshness = AsyncMock(return_value=(True, 30.0))

        results = await monitor.run_check()
        assert results["overall_score"] <= 80

    @pytest.mark.asyncio
    async def test_stale_freshness_score_reduction(self):
        """数据超过1小时未更新 → 扣分 (line 208-209)"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=True)
        monitor.check_freshness = AsyncMock(return_value=(False, 7200.0))

        results = await monitor.run_check()
        assert results["overall_score"] <= 85

    @pytest.mark.asyncio
    async def test_score_clamped(self):
        """分数被限制在 0-100 范围内 (line 212)"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=False)
        monitor.check_freshness = AsyncMock(return_value=(False, 7200.0))

        results = await monitor.run_check()
        assert results["overall_score"] >= 0
        assert results["overall_score"] <= 100


# ============================================================
# run_check 通过数一致性（2026-09-01 修复回归）
# ============================================================
class TestRunCheckPassedConsistency:
    """回归：「评分 55/100 却报 通过 7/7」

    2026-09-01 实测：24h 内 295 次数据质量检查，251 次打出
    「评分: 55/100 … 通过: 7/7」。根因是 freshness 检查项的 dict
    **没有 passed 键**，而统计用 c.get('passed', True) —— 键缺失即
    默认通过。于是 5 条 freshness 规则无论多陈旧都被算作通过，
    只剩 2 条 source_online 真实计分。

    本组用例锁定两件事：
    1. 扣分与「不通过」严格一一对应（评分 100 ⟺ 通过 N/N）
    2. 统计对**缺失 passed 键**是 fail-safe（算不通过，不算通过）
    """

    @staticmethod
    def _passed_count(results):
        return sum(1 for c in results["checks"] if c.get("passed") is True)

    @pytest.mark.asyncio
    async def test_failed_freshness_is_counted_as_not_passed(self):
        """freshness 超时 → 该项必须计入「不通过」，不得因缺键被默认通过"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=True)
        # 全部 5 条规则都陈旧 2 小时 → 每条扣 15 分
        monitor.check_freshness = AsyncMock(return_value=(False, 7200.0))

        results = await monitor.run_check()

        assert results["overall_score"] == 25  # 100 - 5*15
        assert (
            self._passed_count(results) == 3
        )  # 2 条 source_online + 1 横截面（skipped 默认不扣分）通过
        assert len(results["checks"]) == 8

    @pytest.mark.asyncio
    async def test_all_fresh_yields_full_pass(self):
        """全新鲜 → 评分 100 且 通过 7/7（两个口径必须同时满分）"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=True)
        monitor.check_freshness = AsyncMock(return_value=(True, 60.0))

        results = await monitor.run_check()

        assert results["overall_score"] == 100
        assert self._passed_count(results) == 8

    @pytest.mark.asyncio
    async def test_every_check_carries_passed_key(self):
        """任一检查项都不得缺少 passed 键 —— 缺键即统计口径失效"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=False)
        monitor.check_freshness = AsyncMock(return_value=(False, 7200.0))

        results = await monitor.run_check()

        missing = [c for c in results["checks"] if "passed" not in c]
        assert missing == [], f"检查项缺少 passed 键: {missing}"

    @pytest.mark.asyncio
    async def test_missing_passed_key_counts_as_failed(self):
        """统计口径是 fail-safe：报不出状态的检查项算不通过"""
        results = {
            "checks": [
                {"type": "source_online", "source": "tushare", "passed": True},
                {"type": "freshness", "source": "daily_quote"},  # 缺 passed
            ]
        }
        assert self._passed_count(results) == 1

    @pytest.mark.asyncio
    async def test_offline_sources_reduce_passed_count(self):
        """两个数据源离线 → 2 条 source_online 计入不通过"""
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=False)
        monitor.check_freshness = AsyncMock(return_value=(True, 60.0))

        results = await monitor.run_check()

        assert results["overall_score"] == 80  # 100 - 2*10
        assert self._passed_count(results) == 6  # 5 条 freshness + 1 横截面通过


# ============================================================
# 数据库真值新鲜度（2026-09-02 修复，回归防复发）
# ============================================================


class TestFreshnessUsesDatabaseTruth:
    """freshness 必须读数据库真值，不能退化成「容器运行时长」

    背景：mark_update() 在生产侧零调用，self.last_update 恒为 __init__ 播种的
    启动时刻，于是评分变成 uptime 的纯函数（<1h→100 / 1h~24h→55 / >24h→25），
    与真实数据无关 —— 实测 6 次 100→55 跃迁全部落在重启后 60~82 分钟。
    """

    @staticmethod
    def _monitor(now_utc: dt.datetime):
        m = DataQualityMonitor()
        m._now = lambda: now_utc
        return m

    @pytest.mark.asyncio
    async def test_db_truth_overrides_fresh_inmemory_state(self):
        """核心回归：进程内记录很新、库里数据很旧 → 必须判陈旧"""
        now = dt.datetime(2026, 6, 18, 2, 30)  # 北京 10:30 周四，盘中
        m = self._monitor(now)
        rule = DataQualityRule(
            name="t",
            source="test_source",
            max_freshness_minutes=5,
            db_table="some_table",
            db_ts_col="updated_at",
        )
        # 进程内记录"刚刚更新过"（修复前这正是评分虚高的来源）
        m.last_update["test_source"] = now
        # 库里真实数据却是 3 小时前
        m._probe_latest = lambda r: (_Probe_OK, now - dt.timedelta(hours=3))

        ok, delay = await m.check_freshness(rule)

        assert ok is False
        assert delay == pytest.approx(3 * 3600.0)

    @pytest.mark.asyncio
    async def test_score_is_not_a_function_of_uptime(self):
        """同一份陈旧数据，进程刚启动 vs 已跑 5 小时 → 结论必须一致"""
        # 日期选择：须避开节假日窗口（2026-06-19~21 为端午）——
        # 否则 +23h 档会跨进休市日，被 is_trading_day 短路成「不判陈旧」，混淆本用例意图。
        stale = dt.datetime(2026, 6, 16, 2, 30) - dt.timedelta(hours=3)
        rule = DataQualityRule(
            name="t",
            source="test_source",
            max_freshness_minutes=5,
            db_table="some_table",
            db_ts_col="updated_at",
        )
        results = []
        for uptime_hours in (0, 5, 23):
            now = dt.datetime(2026, 6, 16, 2, 30) + dt.timedelta(hours=uptime_hours)
            m = self._monitor(now)
            m._probe_latest = lambda r: (_Probe_OK, stale)
            results.append(await m.check_freshness(rule))
        # 修复前：uptime<1h 判新鲜、之后判陈旧 —— 同一份数据给出两种结论
        assert {ok for ok, _ in results} == {False}, f"结论随时长漂移: {results}"

    @pytest.mark.asyncio
    async def test_market_hours_only_skipped_outside_session(self):
        """盘中数据源：非交易时段不判陈旧（收盘后本就不更新）"""
        m = self._monitor(dt.datetime(2026, 6, 18, 10, 30))  # 北京 18:30 已收盘
        rule = DataQualityRule(
            name="t",
            source="test_source",
            max_freshness_minutes=5,
            db_table="some_table",
            db_ts_col="updated_at",
            market_hours_only=True,
        )
        m._probe_latest = lambda r: (_Probe_OK, dt.datetime(2026, 6, 18, 1, 0))
        ok, delay = await m.check_freshness(rule)
        assert ok is True
        assert delay == 0.0

    @pytest.mark.asyncio
    async def test_empty_table_is_not_fresh(self):
        """表存在但 0 行 = 从未采集，不是"旧"，必须判不通过"""
        m = self._monitor(dt.datetime(2026, 6, 18, 2, 30))
        rule = DataQualityRule(
            name="t",
            source="test_source",
            max_freshness_minutes=24 * 60,
            db_table="some_table",
            db_ts_col="updated_at",
        )
        m.last_update["test_source"] = m._now()  # 进程内谎报"刚更新"
        m._probe_latest = lambda r: (_Probe_EMPTY, None)
        ok, delay = await m.check_freshness(rule)
        assert ok is False
        assert delay == float("inf")

    @pytest.mark.asyncio
    async def test_probe_error_fails_safe(self):
        """查库失败 = 无法判定 → 按不通过计，不得悄悄退回 uptime 口径"""
        m = self._monitor(dt.datetime(2026, 6, 18, 2, 30))
        rule = DataQualityRule(
            name="t",
            source="test_source",
            db_table="some_table",
            db_ts_col="updated_at",
        )
        m.last_update["test_source"] = m._now()
        m._probe_latest = lambda r: (_Probe_ERROR, None)
        ok, delay = await m.check_freshness(rule)
        assert ok is False
        assert delay == float("inf")

    @pytest.mark.asyncio
    async def test_invalid_identifier_never_reaches_sql(self):
        """非法表名/列名必须被白名单拦下，不得拼进 SQL"""
        m = self._monitor(dt.datetime(2026, 6, 18, 2, 30))
        rule = DataQualityRule(
            name="t",
            source="test_source",
            db_table="some_table; DROP TABLE users--",
            db_ts_col="updated_at",
        )
        status, _ = m._probe_latest(rule)
        assert status == _Probe_UNMAPPED

    @pytest.mark.asyncio
    async def test_delay_uses_beijing_clock(self):
        """延迟按北京时间口径计算，与时区无关"""
        m = self._monitor(dt.datetime(2026, 6, 18, 2, 30))  # 北京 10:30
        rule = DataQualityRule(
            name="t",
            source="test_source",
            max_freshness_minutes=120,
            db_table="some_table",
            db_ts_col="updated_at",
        )
        # 北京 09:30 的数据，到北京 10:30 恰好 3600s
        m._probe_latest = lambda r: (_Probe_OK, dt.datetime(2026, 6, 18, 1, 30))
        ok, delay = await m.check_freshness(rule)
        assert ok is True
        assert delay == pytest.approx(3600.0)


class TestTodayIsBeijingAware:
    """_today() 必须按北京时间取值（容器 TZ=UTC，date.today() 会差一天）"""

    def test_midnight_beijing_rolls_to_next_day(self):
        """北京 09-02 01:00 = UTC 09-01 17:00 → _today() 应为 09-02"""
        m = DataQualityMonitor()
        m._now = lambda: dt.datetime(2026, 9, 1, 17, 0)
        assert m._today() == dt.date(2026, 9, 2)

    def test_is_trading_day_follows_beijing_date(self):
        """北京周日 01:00（UTC 周六 17:00）→ 非交易日"""
        m = DataQualityMonitor()
        m._now = lambda: dt.datetime(2026, 8, 29, 17, 0)  # UTC 周六 → 北京周日
        assert m.is_trading_day() is False


# ============================================================
# _probe_completeness：新鲜 ≠ 完整（2026-09-04 加）
#
# 事故：daily_quote 灌库被超时杀掉时只写进 44/5044 只，但 `MAX(updated_at)`
# 是**写入时间戳**，照样显示"刚刚更新" → 每日行情规则连续 3 天判为新鲜，
# 而当日数据完整度只有 0.9%。
# 教益：新鲜度回答"最后一次写入是何时"，完整度回答"那次写入写全了吗"，
# 两者正交，缺一不可 —— 而且截断态比陈旧态更危险，因为它不报错。
#
# ⚠️ 本文件顶部的 `patch.dict("sys.modules", {"prometheus_client": mprom})` 退出时会
# **还原** sys.modules，把块内导入的 services.* 一并删掉。因此测试方法内**不得**再写
# `from services.data_quality import ...` —— 那会触发 services/__init__ 重新执行，
# 撞上 shared.structured_log.get_logger 的 isinstance 断言而失败。
# 统一使用文件顶部已导入的 DataQualityMonitor / DataQualityRule。
# ============================================================


class TestProbeCompleteness:
    @staticmethod
    def _mock_db(row):
        """让 _probe_completeness 的 GROUP BY 查询返回指定行（或 None）"""
        cm = MagicMock()
        db = MagicMock()
        resp = MagicMock()
        resp.first.return_value = row
        db.execute.return_value = resp
        cm.__enter__.return_value = db
        return cm

    def _rule(self, **kw):
        base = {
            "name": "test",
            "source": "daily_quote",
            "db_table": "daily_quote",
            "db_group_col": "trade_date",
            "min_rows_per_day": 1000,
        }
        base.update(kw)
        return DataQualityRule(**base)

    def test_disabled_when_not_configured(self):
        """未配置 db_group_col / min_rows_per_day → 跳过，不查库"""
        rule = DataQualityRule(name="t", source="s", db_table="daily_quote")
        with patch("models.database.get_db_session") as g:
            ok, n = DataQualityMonitor()._probe_completeness(rule)
        assert (ok, n) == (True, -1)
        assert g.call_count == 0

    def test_complete_day_passes(self):
        """最新分区行数达标 → 通过"""
        with patch(
            "models.database.get_db_session",
            return_value=self._mock_db(("2026-09-04", 4892)),
        ):
            ok, n = DataQualityMonitor()._probe_completeness(self._rule())
        assert ok is True
        assert n == 4892

    def test_truncated_day_fails(self):
        """核心回归：最新分区仅 44 行（事故值）→ 判不完整"""
        with patch(
            "models.database.get_db_session",
            return_value=self._mock_db(("2026-09-03", 44)),
        ):
            ok, n = DataQualityMonitor()._probe_completeness(self._rule())
        assert ok is False
        assert n == 44

    def test_empty_table_is_skipped_not_failed(self):
        """空表 → 跳过（"没有数据"由 _probe_latest 的 EMPTY 分支负责，不重复判负）"""
        with patch("models.database.get_db_session", return_value=self._mock_db(None)):
            ok, n = DataQualityMonitor()._probe_completeness(self._rule())
        assert (ok, n) == (True, -1)

    def test_probe_error_does_not_fail_closed(self):
        """探测失败 → 放行，不把"查不到完整度"放大成"数据不新鲜"的误报"""
        cm = MagicMock()
        cm.__enter__.side_effect = RuntimeError("connection lost")
        with patch("models.database.get_db_session", return_value=cm):
            ok, n = DataQualityMonitor()._probe_completeness(self._rule())
        assert (ok, n) == (True, -1)

    @pytest.mark.parametrize(
        "bad_table,bad_col",
        [
            ("daily_quote; DROP TABLE x", "trade_date"),  # 非法表名
            ("daily_quote", "trade_date; --"),  # 非法列名
        ],
    )
    def test_rejects_unsafe_identifiers(self, bad_table, bad_col):
        """标识符不合法 → 跳过且不执行 SQL（防 SQL 注入）"""
        with patch("models.database.get_db_session") as g:
            ok, _ = DataQualityMonitor()._probe_completeness(
                self._rule(db_table=bad_table, db_group_col=bad_col)
            )
        assert ok is True
        assert g.call_count == 0


class TestFreshnessRespectsCompleteness:
    """check_freshness 必须先判完整度，再判新鲜度"""

    @staticmethod
    def _monitor(now):
        m = DataQualityMonitor()
        m._now = lambda: now
        m._today = lambda: now.date()
        return m

    @pytest.mark.asyncio
    async def test_fresh_but_truncated_is_rejected(self):
        """数据刚写入但只写了 0.9% → 必须判不通过（这是截断态的核心风险）"""
        now = dt.datetime(2026, 9, 4, 19, 0, 0)  # Thursday
        m = self._monitor(now)
        m.last_update["daily_quote"] = now - dt.timedelta(seconds=30)  # 极新鲜
        rule = DataQualityRule(
            name="每日行情",
            source="daily_quote",
            max_freshness_minutes=24 * 60,
            db_table="daily_quote",
            db_ts_col="updated_at",
            db_group_col="trade_date",
            min_rows_per_day=1000,
        )
        with patch.object(m, "_probe_completeness", return_value=(False, 44)):
            ok, delay = await m.check_freshness(rule)

        assert ok is False
        assert delay == float("inf")

    @pytest.mark.asyncio
    async def test_fresh_and_complete_passes(self):
        """既新鲜又完整 → 通过"""
        now = dt.datetime(2026, 9, 4, 19, 0, 0)
        m = self._monitor(now)
        m.last_update["daily_quote"] = now - dt.timedelta(seconds=30)
        rule = DataQualityRule(
            name="每日行情",
            source="daily_quote",
            max_freshness_minutes=24 * 60,
            db_table="daily_quote",
            db_group_col="trade_date",
            min_rows_per_day=1000,
        )
        with patch.object(m, "_probe_completeness", return_value=(True, 4892)):
            ok, _ = await m.check_freshness(rule)

        assert ok is True

    @pytest.mark.asyncio
    async def test_rules_without_completeness_config_are_unaffected(self):
        """未配完整度的规则行为不变（不误伤其他数据源）"""
        now = dt.datetime(2026, 9, 4, 19, 0, 0)
        m = self._monitor(now)
        m.last_update["other"] = now - dt.timedelta(seconds=30)
        rule = DataQualityRule(name="o", source="other", max_freshness_minutes=5)
        ok, _ = await m.check_freshness(rule)
        assert ok is True


class TestCoerceTs:
    """_coerce_ts：把驱动返回的原始时间戳规整为 datetime（2026-10-11 实测崩溃配套）。

    事故形态：`MAX(col)` 是 SQL 表达式 → SQLAlchemy 不套用列类型 → SQLite 返回 str
    → `to_beijing(str)` 抛 AttributeError，整条巡检循环每 5 分钟崩一次。
    """

    def test_string_iso_like(self):
        from services.data_quality import _coerce_ts

        assert _coerce_ts("2026-06-19 15:39:22") == dt.datetime(2026, 6, 19, 15, 39, 22)
        assert _coerce_ts("2026-06-19T15:39:22") == dt.datetime(2026, 6, 19, 15, 39, 22)
        assert _coerce_ts("2026-06-19") == dt.datetime(2026, 6, 19)

    def test_datetime_and_date_passthrough(self):
        from services.data_quality import _coerce_ts

        d = dt.datetime(2026, 6, 19, 15, 39, 22)
        assert _coerce_ts(d) is d
        assert _coerce_ts(dt.date(2026, 6, 19)) == d.replace(hour=0, minute=0, second=0)

    def test_epoch_numbers(self):
        from services.data_quality import _coerce_ts

        assert _coerce_ts(0) == dt.datetime(1970, 1, 1)  # UTC 口径
        assert _coerce_ts(True) is None, "bool 是 int 子类，必须显式排除"

    @pytest.mark.parametrize("bad", ["not-a-date", "", None, {"a": 1}, object()])
    def test_unparsable_returns_none(self, bad):
        from services.data_quality import _coerce_ts

        assert _coerce_ts(bad) is None


# ============================================================
# 价格合理性校验（2026-11-26 落地 disc-20261027-02）
# ============================================================


class TestPriceSanity:
    """`daily_quote` 只有实际价、没有复权因子，所以两类失真必须被识别。

    · fat finger：0 / 负数 / 9999 这类哨兵价，一旦进收益序列会把均值方差带偏，
      而且**不报错**（0 元收盘算出来是 -100%）。
    · dual price：某处用 `close` 环比算收益、另一处用 `pct_change`，遇除权日两者打架，
      前者出现假跌 —— 同样不报错，只是让回测悄悄失真。

    这个类的作用不只是"校验器能跑"，而是**证明它不是恒绿**：干净样本必须通过，
    注入坏样本必须被抓。少了后半段，任何校验器都能骗过测试。
    """

    @staticmethod
    def _bar(date: str, close: float, pre: float, pct: float, hi=None, lo=None, op=None):
        hi = hi if hi is not None else max(close, pre) * 1.02
        lo = lo if lo is not None else min(close, pre) * 0.98
        op = op if op is not None else pre
        return {
            "trade_date": date,
            "open": op,
            "high": hi,
            "low": lo,
            "close": close,
            "pre_close": pre,
            "pct_change": pct,
            "volume": 10000,
            "amount": close * 10000,
        }

    def test_dual_price_and_fat_finger(self):
        """两类失真都必须被抓 —— 用例本身要能失败，才证明防护有效。"""
        from services.price_sanity import audit_bars, screen_bars

        clean = [
            self._bar("2026-11-18", 10.0, 9.8, 2.04),
            self._bar("2026-11-19", 10.2, 10.0, 2.00),
            self._bar("2026-11-20", 10.1, 10.2, -0.98),
        ]

        # ① 先证干净：校验器不许乱报（否则下面"抓到"没有意义）
        base = audit_bars(clean)
        assert base["ok"] is True, f"干净样本被误判：{base['bad']}"
        assert base["bad"] == [] and base["drifts"] == [] and base["jumps"] == []

        # ② fat finger：0 价与 9999 哨兵价必须被剔除
        fat = clean + [
            self._bar("2026-11-21", 0.0, 10.1, -100.0, hi=0.0, lo=0.0, op=0.0),
            self._bar("2026-11-22", 9999.0, 10.1, 2.0, hi=9999.0, lo=10.0),
        ]
        rep = audit_bars(fat)
        assert rep["ok"] is False, "fat finger 没被拦"
        assert len(rep["bad"]) == 2, f"应拦 2 条，实际 {rep['bad']}"
        kept, dropped = screen_bars(fat)
        assert len(kept) == 3 and len(dropped) == 2

        # ③ dual price：close 相对 pre_close +58%，而 pct_change 只记 +2%
        #    （等价于一路用复权价、一路用实际价，除权日就会出现这种组合）
        drift = clean + [self._bar("2026-11-23", 15.8, 10.0, 2.0, hi=16.0, lo=9.9)]
        rep2 = audit_bars(drift)
        assert rep2["drifts"], "复权口径漂移没被识别"
        assert rep2["drifts"][0]["drift_pct"] > 0.5
        # 漂移是**告警**不是硬错误：数据本身可以真实存在（除权日），不该被静默丢弃
        assert rep2["ok"] is True and len(rep2["bad"]) == 0

        # ④ 单日跳变只告警、不过滤（新股首日/复牌不受涨跌停约束）
        surge = clean + [self._bar("2026-11-24", 14.0, 10.0, 40.0)]
        rep3 = audit_bars(surge)
        assert rep3["jumps"], "超阈值跳变没被报出来"
        assert rep3["ok"] is True, "跳变不该被当成硬错误剔除"


# ============================================================
# 日级横截面体检（2026-12-30，disc-20261224-01）
# ============================================================
class TestCrossSectionCheck:
    """换源日量能 ×100 / 覆盖度塌方 / OHLC 矛盾必须在 run_check 产出 fail 检查项并扣分。"""

    @staticmethod
    def _rows(days: int = 21, n_stocks: int = 10, last_volume_mult: float = 1.0) -> list[dict]:
        rows = []
        for d in range(days):
            date_str = f"2026-11-{d + 1:02d}" if d < 30 else f"2026-12-{d - 29:02d}"
            is_last = d == days - 1
            for i in range(n_stocks):
                vol = 100.0 * (last_volume_mult if is_last else 1.0)
                rows.append(
                    {
                        "code": f"60000{i}",
                        "trade_date": date_str,
                        "open": 10.0,
                        "high": 10.5,
                        "low": 9.8,
                        "close": 10.2,
                        "volume": vol,
                        "amount": 1020.0,
                    }
                )
        return rows

    @staticmethod
    def _monitor(rows):
        monitor = DataQualityMonitor()
        monitor.check_data_source_online = AsyncMock(return_value=True)
        monitor.check_freshness = AsyncMock(return_value=(True, 30.0))
        monitor.cross_section_provider = lambda: rows
        return monitor

    @pytest.mark.asyncio
    async def test_volume_switch_day_fails_and_deducts(self):
        monitor = self._monitor(self._rows(last_volume_mult=100.0))
        results = await monitor.run_check()
        cs = [c for c in results["checks"] if c.get("type") == "cross_section"][0]
        assert cs["passed"] is False and cs["level"] == "fail"
        assert cs["volume_ratio"] >= 4.0 and cs["baseline_volume_ratio"] >= 3.0
        assert any("volume_ratio" in r for r in cs["reasons"])
        assert results["overall_score"] < 100
        assert results["cross_section"]["level"] == "fail"

    @pytest.mark.asyncio
    async def test_normal_cross_section_passes(self):
        monitor = self._monitor(self._rows(last_volume_mult=1.0))
        results = await monitor.run_check()
        cs = [c for c in results["checks"] if c.get("type") == "cross_section"][0]
        assert cs["passed"] is True and cs["level"] == "pass"
        assert results["overall_score"] == 100

    @pytest.mark.asyncio
    async def test_amount_zero_jump_and_ohlc_bad_and_low_coverage(self):
        rows = self._rows()
        # 最后一天：8/10 行 amount=0（跳增 80pp）+ 1 行 OHLC 矛盾 + 只保留 5 行（coverage≈0.5）
        last_rows = [r for r in rows if r["trade_date"] == "2026-11-21"]
        rows = [r for r in rows if r["trade_date"] != "2026-11-21"]
        last_rows = last_rows[:5]
        for r in last_rows[:4]:
            r["amount"] = 0.0
        last_rows[0]["high"] = 1.0  # high < open/close → ohlc_bad
        rows.extend(last_rows)
        res = DataQualityMonitor.evaluate_cross_section(rows)
        assert res["level"] == "fail" and res["passed"] is False
        joined = "；".join(res["reasons"])
        assert "amount_zero_ratio" in joined and "coverage" in joined and "ohlc_bad" in joined
        assert res["amount_zero_ratio"] >= 0.2 and res["ohlc_bad"] == 1 and res["coverage"] < 0.95
