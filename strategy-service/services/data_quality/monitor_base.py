"""数据质量监控器基础 mixin：时间、规则初始化与交易日历判定。"""

from datetime import date, datetime
from typing import Any

from shared.trading_calendar import is_trading_time, to_beijing

from .contracts import _DataQualityMonitorContract
from .metrics import data_freshness_seconds
from .models import DataQualityRule


class _MonitorBase(_DataQualityMonitorContract):
    """时间/规则初始化与交易日历判定"""

    def _now(self) -> datetime:
        """可 mock 的时间获取方法"""
        return datetime.now()

    def _today(self) -> date:
        """可 mock 的日期获取方法。

        按**北京时间**取值：容器内 TZ=UTC，``date.today()`` 在北京 00:00–08:00
        期间会返回前一天，导致交易日判断整体错位一天。
        """
        return to_beijing(self._now()).date()

    def __init__(self):
        # db_table/db_ts_col = 新鲜度的数据库真值来源。
        # 此前 freshness 只读进程内 self.last_update，而 mark_update() 在生产侧
        # **零调用** —— 于是 last_update 恒为 __init__ 播种的启动时刻，
        # 评分退化成「容器运行时长」的纯函数（<1h→100、1h~24h→55、>24h→25），
        # 与真实数据毫无关系（2026-09-02 实测：6 次 100→55 跃迁全部落在重启后
        # 60~82 分钟）。改为查库后，评分才真正反映「数据有多旧」。
        self.rules: list[DataQualityRule] = [
            DataQualityRule(
                "每日行情",
                "daily_quote",
                max_freshness_minutes=24 * 60,
                db_table="daily_quote",
                db_ts_col="updated_at",
                # 2026-09-04 加：updated_at 是**写入时间戳**，灌库被中断只写进
                # 44/5044 只时它照样显示"刚刚更新"（09-02~09-04 事故中本规则连绿 3 天）。
                # 必须按 trade_date 分区查行数才能识别截断。
                db_group_col="trade_date",
                min_rows_per_day=1000,
            ),
            DataQualityRule(
                "实时行情",
                "realtime_quote",
                max_freshness_minutes=10,
                db_table="minute_quote_metadata",
                db_ts_col="updated_at",
                market_hours_only=True,
            ),
            DataQualityRule(
                "指数行情",
                "index_quote",
                max_freshness_minutes=10,
                db_table="index_snapshots",
                db_ts_col="recorded_at",
                market_hours_only=True,
            ),
            # 北向资金：QTS 库内无对应存储表（Claw 侧用东财 kamt 接口，未落 QTS）。
            # 保持未映射 → 有数据接入前会稳定判不通过，属如实暴露缺口。
            DataQualityRule(
                "北向资金",
                "northbound_flow",
                max_freshness_minutes=60,
                market_hours_only=True,
            ),
            DataQualityRule(
                "股票池",
                "stock_pool",
                max_freshness_minutes=24 * 60,
                db_table="stock_pool",
                db_ts_col="updated_at",
            ),
        ]
        self.last_check_time: datetime | None = None
        self.last_update: dict[str, datetime] = {}
        # 日级横截面样本提供者（可注入测试）：返回 [{code,trade_date,open,high,low,close,volume,amount}]
        self.cross_section_provider: Any = None
        self.enable_cross_section_db: bool = True
        # 初始化所有规则的数据新鲜度时间戳为当前时间，避免启动时因"从未更新"全部扣分
        for rule in self.rules:
            self.last_update[rule.source] = self._now()

    def is_trading_day(self) -> bool:
        """判断是否为A股交易日（**复用 shared.trading_calendar 单一真源**）。

        2026-10-11 审计 P1-9：此前是「周一至周五」的**第二份实现**（且 docstring
        谎称"非中国节假日"）→ 国庆等节假日被判为交易日（10-01 实测 trading_day=True）。
        现统一委派给 shared 版（含休市表 + fail-open 年份校验），避免两份实现各自漂移。
        """
        from shared.trading_calendar import is_trading_day as _shared_is_trading_day

        return _shared_is_trading_day(self._today())

    def is_trading_hours(self) -> bool:
        """判断是否在A股交易时段（**北京时间**口径）。

        复用 :mod:`shared.trading_calendar` 单一真源。此前直接拿 ``_now().hour``
        与 ``CHINA_MARKET_HOURS=(9,15)`` 比较，而 ``_now()`` 在容器内是 **UTC**
        —— 于是"交易时段"实际被判成北京时间 17:00–23:00，与真实盘中完全错位。
        """
        return is_trading_time(self._now())

    def mark_update(self, source: str):
        """标记数据源已更新"""
        self.last_update[source] = self._now()
        data_freshness_seconds.labels(data_source=source).set(0)
