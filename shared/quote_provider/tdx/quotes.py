"""TdxQuoteProvider 行情 mixin：单只/批量实时行情与指数行情。"""

from datetime import datetime
from typing import Any

from .contracts import _TdxQuoteProviderContract


class _QuotesMixin(_TdxQuoteProviderContract):
    """单只/批量实时行情与指数行情"""

    def get_realtime_quote(self, ts_code: str) -> dict[str, Any]:
        """获取单只股票实时行情"""
        result = self._call_mcp(
            "get_quotes",
            {
                "codes": [ts_code],
                "fields": [
                    "code",
                    "name",
                    "price",
                    "open",
                    "high",
                    "low",
                    "pre_close",
                    "change",
                    "pct_change",
                    "volume",
                    "amount",
                ],
            },
        )
        if result and len(result) > 0:
            return self._format_quote(ts_code, result[0])
        return self._empty_quote(ts_code)

    def get_batch_realtime(self, ts_codes: list[str]) -> list[dict[str, Any]]:
        """批量获取多只股票实时行情"""
        result = self._call_mcp(
            "get_quotes",
            {
                "codes": ts_codes,
                "fields": [
                    "code",
                    "name",
                    "price",
                    "open",
                    "high",
                    "low",
                    "pre_close",
                    "change",
                    "pct_change",
                    "volume",
                    "amount",
                ],
            },
        )
        if not result:
            return [self._empty_quote(c) for c in ts_codes]
        quote_map = {self._normalize_code(r.get("code", "")): r for r in result}
        return [self._format_quote(c, quote_map.get(self._normalize_code(c), {})) for c in ts_codes]

    def get_index_realtime(self, index_codes: list[str] | None = None) -> list[dict[str, Any]]:
        """获取指数行情"""
        codes = index_codes or list(self.INDEX_CODES.keys())
        result = self._call_mcp(
            "get_quotes",
            {
                "codes": codes,
                "fields": ["code", "name", "price", "pct_change"],
            },
        )
        if not result:
            return [self._empty_index(c) for c in codes]
        quote_map = {self._normalize_code(r.get("code", "")): r for r in result}
        return [
            {
                "code": c.split(".")[0],
                "name": self.INDEX_CODES.get(c, c),
                "price": float(quote_map.get(self._normalize_code(c), {}).get("price", 0)),
                "pct_change": float(
                    quote_map.get(self._normalize_code(c), {}).get("pct_change", 0)
                ),
                "timestamp": datetime.now().isoformat(),
                "source": "tdx",
            }
            for c in codes
        ]
