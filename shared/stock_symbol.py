"""A 股证券代码到 ts_code 的统一规范化工具。

口径与 ``strategy-service/services/report_instruments.py:classify_board`` 对齐：
- 北交所：4/8/92 开头（43/83/87/88/92 等）
- 上交所：6/9/5 开头（600/601/603/605/688/689/900/5xxxxx 等）
- 深交所：0/2/3 开头（000/001/002/003/004/200/300/301 等）
- 已带 ``.`` 后缀的代码只做去空白/大写，原样返回
- 未知前缀按调用方指定的 ``fallback_suffix`` 兜底（默认 ``SH``，传 ``None`` 则原样返回）
"""

from __future__ import annotations


def normalize_ts_code(code: str, *, fallback_suffix: str | None = "SH") -> str:
    """将普通代码（如 ``920002``）或已带后缀代码规范为 ts_code（如 ``920002.BJ``）。"""
    value = str(code or "").strip().upper()
    if not value or "." in value:
        return value
    if value.startswith(("4", "8", "92")):
        return f"{value}.BJ"
    if value.startswith(("6", "9", "5")):
        return f"{value}.SH"
    if value.startswith(("0", "2", "3")):
        return f"{value}.SZ"
    return f"{value}.{fallback_suffix}" if fallback_suffix else value
