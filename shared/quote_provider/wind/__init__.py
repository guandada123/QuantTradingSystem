"""
Wind 万得行情数据提供者（门面）

利用 Wind AIFin Market CLI 提供实时行情、K线、指数和基本面数据。

依赖:
  - Node.js (npx/node)
  - Wind MCP Skill: ~/.agents/skills/wind-mcp-skill/scripts/cli.mjs
  - Wind API Key: ~/.wind-aifinmarket/config

Docker 兼容:
  - 环境变量 WIND_CLI_PATH 可覆盖 CLI 路径（如挂载到容器内的位置）
  - 环境变量 WIND_AVAILABLE=0 可强制禁用 Wind（即使 CLI 文件存在）

配置: 在容器环境变量设置 QTS_DATA_SOURCE=wind 生效。

实现拆分至：
- cli.py：WIND_CLI / DEFAULT_INDEX_CODES / _wind_available / _call_cli /
  _to_float / _to_int / _ts_code_to_wind / _plain_code
- provider.py：WindQuoteProvider

外部导入路径 ``shared.quote_provider.wind.{WindQuoteProvider, WIND_CLI,
DEFAULT_INDEX_CODES, _call_cli, ...}`` 保持不变。
"""

import logging

from .cli import (
    DEFAULT_INDEX_CODES,
    WIND_CLI,
    _call_cli,
    _plain_code,
    _to_float,
    _to_int,
    _ts_code_to_wind,
    _wind_available,
)
from .provider import WindQuoteProvider

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_INDEX_CODES",
    "WIND_CLI",
    "WindQuoteProvider",
    "_call_cli",
    "_plain_code",
    "_to_float",
    "_to_int",
    "_ts_code_to_wind",
    "_wind_available",
    "logger",
]
