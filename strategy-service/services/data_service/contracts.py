"""DataService 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``DataService`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from typing import Any


class _DataServiceContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 DataService 覆盖）"""

    # 由 _BaseMixin.__init__ 赋值
    tushare_token: str | None
    _spot_cache: Any
    _spot_cache_time: Any
    _factory: Any

    def _get_name(self, ts_code: str) -> str:
        raise NotImplementedError

    def _empty_quote(self, ts_code: str) -> dict:
        raise NotImplementedError

    def get_stock_realtime_quote(self, ts_code: str) -> dict[str, Any]:
        raise NotImplementedError

    def get_stock_batch_realtime(self, ts_codes: list[str]) -> list[dict]:
        raise NotImplementedError

    def _call_provider_with_fallback(self, method_getter, validator, *args, **kwargs):
        raise NotImplementedError

    def _is_rate_limit_error(self, err: Exception) -> bool:
        raise NotImplementedError

    @staticmethod
    def _in_cooldown(key: str) -> bool:
        raise NotImplementedError

    @staticmethod
    def _note_success(key: str):
        raise NotImplementedError

    def _note_failure(self, key: str, source: str, method_name: str, err: Exception):
        raise NotImplementedError

    def get_index_realtime_quote(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def _fetch_index_via_tencent(self, index_map: dict) -> list[dict[str, Any]]:
        raise NotImplementedError

    @staticmethod
    def _screen_quotes(
        bars: list[dict[str, Any]], ts_code: str, source: str
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_stock_daily_quote(
        self,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def _db_select_daily_quote(self, ts_code: str, start_date: str, end_date: str):
        raise NotImplementedError

    def get_stock_fundamental(self, ts_code: str) -> dict[str, Any]:
        raise NotImplementedError

    def get_stock_pool(self, industry: str | None = None, limit: int = 50) -> list[dict]:
        raise NotImplementedError

    def _fetch_symbols_from_pool(self) -> list[str]:
        raise NotImplementedError

    def _do_db_upsert(self, ts_code: str, rows: list[dict]):
        raise NotImplementedError

    def _sleep_rate_limit(self):
        raise NotImplementedError

    def sync_daily_data(self, symbols: list[str] | None = None, days: int = 30) -> dict[str, Any]:
        raise NotImplementedError

    def scan_market(self, top_n: int = 20, strategy_filter: str = "all") -> list[dict]:
        raise NotImplementedError

    def generate_review(self, review_date: str) -> dict:
        raise NotImplementedError
