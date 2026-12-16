"""TdxQuoteProvider 历史与基本面 mixin：日线 K 线与指标查询。"""

from typing import Any

from .contracts import _TdxQuoteProviderContract


class _HistoryMixin(_TdxQuoteProviderContract):
    """日线 K 线与指标查询"""

    def get_daily_kline(
        self,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """获取日K线"""
        result = self._call_mcp(
            "get_kline",
            {
                "code": ts_code,
                "period": "day",
                "count": limit,
            },
        )
        if not result:
            return []
        # tdx K线返回格式：[date, open, high, low, close, volume, amount]
        formatted = []
        for row in result:
            if isinstance(row, dict):
                formatted.append(
                    {
                        "ts_code": ts_code,
                        "trade_date": str(row.get("date", "")),
                        "open": float(row.get("open", 0)),
                        "high": float(row.get("high", 0)),
                        "low": float(row.get("low", 0)),
                        "close": float(row.get("close", 0)),
                        "volume": int(row.get("volume", 0)),
                        "amount": float(row.get("amount", 0)),
                        "source": "tdx",
                    }
                )
            elif isinstance(row, list | tuple):
                formatted.append(
                    {
                        "ts_code": ts_code,
                        "trade_date": str(row[0]) if len(row) > 0 else "",
                        "open": float(row[1]) if len(row) > 1 else 0,
                        "high": float(row[2]) if len(row) > 2 else 0,
                        "low": float(row[3]) if len(row) > 3 else 0,
                        "close": float(row[4]) if len(row) > 4 else 0,
                        "volume": int(row[5]) if len(row) > 5 else 0,
                        "amount": float(row[6]) if len(row) > 6 else 0,
                        "source": "tdx",
                    }
                )
        return formatted[-limit:]

    def get_fundamental(self, ts_code: str) -> dict[str, Any]:
        """获取基本面数据（通过 tdx_indicator_select 或 tdx_api_data）"""
        result = self._call_mcp(
            "get_indicators",
            {
                "code": ts_code,
                "indicators": ["pe_ttm", "pb", "total_mv", "circ_mv"],
            },
        )
        if not result:
            return {}
        return {
            "ts_code": ts_code,
            "pe_ttm": float(result.get("pe_ttm", 0)),
            "pb": float(result.get("pb", 0)),
            "ps_ttm": float(result.get("ps_ttm", 0)),
            "total_mv": float(result.get("total_mv", 0)),
            "circ_mv": float(result.get("circ_mv", 0)),
        }
