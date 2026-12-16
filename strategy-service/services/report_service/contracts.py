"""ReportService 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``ReportService`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from typing import Any


class _ReportServiceContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 ReportService 覆盖）"""

    # 由门面类 ReportService.__init__ 赋值
    stock_pool: list[str]

    def _get_stock_name(self, ts_code: str) -> str:
        raise NotImplementedError

    def _fetch_backtest_data(self, ts_code: str, start: str, end: str) -> list[dict]:
        raise NotImplementedError

    def _default_start_date(self, report_type: str, end_date: str) -> str:
        raise NotImplementedError

    @classmethod
    def _wf_is_trustworthy(cls, wf: dict | None) -> bool:
        raise NotImplementedError

    @classmethod
    def _wf_rank_score(cls, rec: dict, wf_validated: dict) -> float:
        raise NotImplementedError

    @classmethod
    def _rank_trades_first(cls, records: list[dict], score_key, limit: int) -> list[dict]:
        raise NotImplementedError

    @classmethod
    def _select_wf_candidates(cls, all_results: list[dict], limit: int = 50) -> list[dict]:
        raise NotImplementedError

    def _format_markdown(
        self,
        summary: dict,
        top_strategies: list[dict],
        stock_ranking: list[dict],
        wf_validated: dict,
        report_label: str,
    ) -> str:
        raise NotImplementedError

    def _format_feishu_card(
        self,
        summary: dict,
        top_strategies: list[dict],
        stock_ranking: list[dict],
        wf_validated: dict,
        report_label: str,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def generate_daily_report(
        self, target_date: str | None = None, strategies: list[str] | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    @classmethod
    def _probe_data_freshness(cls, min_complete_rows: int = 1000) -> dict[str, Any]:
        raise NotImplementedError
