"""DataQualityMonitor 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``DataQualityMonitor`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from datetime import date, datetime

from .models import DataQualityRule


class _DataQualityMonitorContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 DataQualityMonitor 覆盖）"""

    # 由 _MonitorBase.__init__ 赋值
    rules: list[DataQualityRule]
    last_check_time: datetime | None
    last_update: dict[str, datetime]

    def _now(self) -> datetime:
        raise NotImplementedError

    def _today(self) -> date:
        raise NotImplementedError

    def is_trading_day(self) -> bool:
        raise NotImplementedError

    def is_trading_hours(self) -> bool:
        raise NotImplementedError

    def mark_update(self, source: str) -> None:
        raise NotImplementedError

    async def check_data_source_online(self, source_name: str) -> bool:
        raise NotImplementedError

    def _probe_latest(self, rule: DataQualityRule) -> tuple[str, datetime | None]:
        raise NotImplementedError

    def _probe_completeness(self, rule: DataQualityRule) -> tuple[bool, int]:
        raise NotImplementedError

    async def check_freshness(self, rule: DataQualityRule) -> tuple[bool, float]:
        raise NotImplementedError

    async def check_gaps(self, source: str, symbol: str, timestamps: list[datetime]) -> int:
        raise NotImplementedError

    async def check_anomalies(
        self, source: str, values: list[float], threshold: float = 3.0
    ) -> int:
        raise NotImplementedError

    async def check_cross_section(self) -> dict:
        raise NotImplementedError

    async def run_check(self) -> dict:
        raise NotImplementedError

    async def run_loop(self, interval: int = 300) -> None:
        raise NotImplementedError
