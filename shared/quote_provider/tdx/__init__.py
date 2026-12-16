"""
通达信行情数据提供者（基于 tdx-connector MCP，门面）

通过 tdx-connector HTTP API 获取实时行情。
支持两种运行模式：
- docker: 连接 docker-compose 中的 tdx-connector 服务 (http://tdx-connector:8300)
- local: 连接本地 MCP 进程（开发环境）

实现拆分至：
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- base.py：_BaseMixin（INDEX_CODES / __init__ / name / _normalize_code / _format_quote /
  _empty_quote / _empty_index）
- client.py：_ClientMixin（_call_mcp）
- quotes.py：_QuotesMixin（get_realtime_quote / get_batch_realtime / get_index_realtime）
- history.py：_HistoryMixin（get_daily_kline / get_fundamental）

各子模块 logger 显式命名 shared.quote_provider.tdx。
外部导入路径 ``shared.quote_provider.tdx.TdxQuoteProvider`` 保持不变。
"""

import logging

from shared.quote_provider.base import QuoteProvider

from .base import _BaseMixin
from .client import _ClientMixin
from .history import _HistoryMixin
from .quotes import _QuotesMixin

logger = logging.getLogger(__name__)

__all__ = ["TdxQuoteProvider", "logger"]


class TdxQuoteProvider(_BaseMixin, _ClientMixin, _QuotesMixin, _HistoryMixin, QuoteProvider):
    """基于通达信 MCP 的实现。

    代码规范转换：通达信使用纯数字代码 + 市场后缀（如 000001.SZ），
    与 Tushare 的 ts_code 一致，无需额外转换。
    """
