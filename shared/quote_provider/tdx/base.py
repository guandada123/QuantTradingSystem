"""TdxQuoteProvider 基础 mixin：类属性、初始化、代码规范化与行情格式转换。"""

import logging
import os
from datetime import datetime
from typing import Any

from .contracts import _TdxQuoteProviderContract

logger = logging.getLogger("shared.quote_provider.tdx")


class _BaseMixin(_TdxQuoteProviderContract):
    """类属性、初始化、代码规范化与行情格式转换"""

    INDEX_CODES = {
        "000001.SH": "上证指数",
        "399001.SZ": "深证成指",
        "399006.SZ": "创业板指",
        "000688.SH": "科创50",
        "899050.BJ": "北证50",
        "000300.SH": "沪深300",
        "000905.SH": "中证500",
        "000852.SH": "中证1000",
    }

    def __init__(
        self,
        api_url: str | None = None,
        mcp_cmd: str | None = None,
    ):
        """
        Args:
            api_url: tdx-connector HTTP API 地址（docker 环境）
            mcp_cmd: MCP 进程启动命令（local 开发环境）
        """
        self._api_url = api_url or os.getenv("TDX_CONNECTOR_URL", "")
        self._mcp_cmd = mcp_cmd or os.getenv("TDX_MCP_CMD", "")
        self._mcp_process = None
        self._ready = bool(self._api_url) or bool(self._mcp_cmd)

        if not self._ready:
            logger.warning("TdxQuoteProvider: 未配置 API URL 或 MCP 命令，将返回空数据")
        else:
            logger.info(f"TdxQuoteProvider: 初始化完成 (api_url={self._api_url or 'none'})")

    def name(self) -> str:
        return "tdx"

    def _normalize_code(self, code: str) -> str:
        """规范化证券代码"""
        code = code.strip().upper()
        if "." in code:
            return code
        if code.startswith("6") or code.startswith("9"):
            return f"{code}.SH"
        if code.startswith("0") or code.startswith("3") or code.startswith("2"):
            return f"{code}.SZ"
        if code.startswith("4") or code.startswith("8"):
            return f"{code}.BJ"
        return code

    def _format_quote(self, ts_code: str, raw: dict) -> dict[str, Any]:
        """格式化行情数据"""
        return {
            "ts_code": ts_code,
            "name": raw.get("name", ts_code),
            "price": float(raw.get("price", 0)),
            "open": float(raw.get("open", 0)),
            "high": float(raw.get("high", 0)),
            "low": float(raw.get("low", 0)),
            "pre_close": float(raw.get("pre_close", 0)),
            "change": float(raw.get("change", 0)),
            "pct_change": float(raw.get("pct_change", 0)),
            "volume": int(raw.get("volume", 0)),
            "amount": float(raw.get("amount", 0)),
            "trade_date": raw.get("trade_date", datetime.now().strftime("%Y%m%d")),
            "timestamp": datetime.now().isoformat(),
            "source": "tdx",
        }

    def _empty_quote(self, ts_code: str) -> dict[str, Any]:
        return {
            "ts_code": ts_code,
            "name": ts_code,
            "price": 0.0,
            "pct_change": 0.0,
            "volume": 0,
            "timestamp": datetime.now().isoformat(),
            "source": "tdx",
        }

    def _empty_index(self, code: str) -> dict[str, Any]:
        return {
            "code": code.split(".", maxsplit=1)[0],
            "name": self.INDEX_CODES.get(code, code),
            "price": 0.0,
            "pct_change": 0.0,
            "timestamp": datetime.now().isoformat(),
            "source": "tdx",
        }
