"""TdxQuoteProvider 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``TdxQuoteProvider`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from typing import Any


class _TdxQuoteProviderContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 TdxQuoteProvider 覆盖）"""

    # 由 _BaseMixin 赋值/定义
    INDEX_CODES: dict[str, str]
    _api_url: str | None
    _mcp_cmd: str | None
    _mcp_process: Any
    _ready: bool

    def _call_mcp(self, action: str, params: dict) -> Any:
        raise NotImplementedError

    def _normalize_code(self, code: str) -> str:
        raise NotImplementedError

    def _format_quote(self, ts_code: str, raw: dict) -> dict[str, Any]:
        raise NotImplementedError

    def _empty_quote(self, ts_code: str) -> dict[str, Any]:
        raise NotImplementedError

    def _empty_index(self, code: str) -> dict[str, Any]:
        raise NotImplementedError
