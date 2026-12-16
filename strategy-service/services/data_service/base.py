"""DataService 基础 mixin：初始化、数据源切换与通用辅助。"""

from datetime import datetime

from services.data_models import EMPTY_QUOTE_FIELDS
from shared.structured_log import get_logger

from .contracts import _DataServiceContract

logger = get_logger("services.data_service")


class _BaseMixin(_DataServiceContract):
    """初始化、数据源切换与通用辅助"""

    def __init__(self, tushare_token: str | None = None, data_source: str | None = None):
        self.tushare_token = tushare_token
        self._spot_cache = None
        self._spot_cache_time = None

        # 初始化 QuoteProviderFactory
        from core.config import settings

        from shared.quote_provider import QuoteProviderFactory

        source: str = data_source or getattr(settings, "QTS_DATA_SOURCE", "tushare")  # type: ignore[assignment]
        self._factory = QuoteProviderFactory(
            default_source=source,
            tdx={
                "api_url": getattr(settings, "TDX_CONNECTOR_URL", "") or "",
                "mcp_cmd": getattr(settings, "TDX_MCP_CMD", "") or "",
            },
            tushare={"token": tushare_token or ""},
        )
        logger.info("DataService v4 初始化完成", source=source)

    @property
    def pro(self):
        """兼容旧接口（deprecated）：Tushare pro API 直连已移除"""
        logger.warning("DataService.pro 已废弃，请通过 provider 接口获取数据")

    def set_data_source(self, source: str):
        """动态切换数据源"""
        self._factory.set_default_source(source)
        logger.info("DataService 数据源切换为", source=source)

    # ---- 辅助方法 ----

    def _get_name(self, ts_code: str) -> str:
        from services.data_models import STOCK_NAME_MAP

        name: str = STOCK_NAME_MAP.get(ts_code, ts_code)
        return name

    def _empty_quote(self, ts_code: str) -> dict:
        return {
            "ts_code": ts_code,
            "name": self._get_name(ts_code),
            **EMPTY_QUOTE_FIELDS,
            "timestamp": datetime.now().isoformat(),
        }
