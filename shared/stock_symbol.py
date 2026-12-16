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


def tencent_market_prefix(code: str) -> str:
    """返回腾讯行情接口市场前缀（sh/sz/bj），接受 6 位码、ts_code 或 sh600519 形式。"""
    value = str(code or "").strip().upper()
    if value[:2] in ("SH", "SZ", "BJ"):
        return value[:2].lower()
    if "." in value:
        base, suffix = value.split(".", 1)
        if suffix in ("SH", "SZ", "BJ"):
            return suffix.lower()
        value = base
    if value.startswith(("4", "8", "92")):
        return "bj"
    if value.startswith(("6", "9", "5")):
        return "sh"
    if value.startswith(("0", "2", "3")):
        return "sz"
    return "sz"


def tencent_symbol(code: str) -> str:
    """规范为腾讯行情符号（如 920002.BJ → bj920002、600519 → sh600519）。"""
    value = str(code or "").strip()
    if not value:
        return ""
    upper = value.upper()
    if upper[:2] in ("SH", "SZ", "BJ") and len(upper) > 2:
        base = value[2:].split(".", 1)[0]
    else:
        base = value.split(".", 1)[0]
    return f"{tencent_market_prefix(value)}{base}"
