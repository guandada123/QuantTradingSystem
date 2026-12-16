"""A 股证券代码到 ts_code 的统一规范化工具。

口径与 ``strategy-service/services/report_instruments.py:classify_board`` 对齐：
- 北交所：4/8/92 开头（43/83/87/88/92 等）
- 上交所：6/9/5 开头（600/601/603/605/688/689/900/5xxxxx 沪市基金/ETF 等）
- 深交所：0/2/3/15/16/18 开头（000/001/002/003/004/200/300/301 与 159915 等深市 ETF）
- 已带 ``.`` 后缀的代码只做去空白/大写，原样返回
- 未知前缀按调用方指定的 ``fallback_suffix`` 兜底（默认 ``SH``，传 ``None`` 则原样返回）

``market_prefix`` 是行情接口（腾讯 ``sh/sz/bj`` 前缀）的**唯一真源**。
2026-12-16（disc-20261204-01）：5 开头沪市 ETF（588170）此前被二元前缀误判 ``sz`` → 补 5→SH；
深市 15/16/18（159915）此前落未知兜底 SH → 补进 SZ。
"""

from __future__ import annotations

_SUFFIX_TO_MARKET_PREFIX = {"SH": "sh", "SZ": "sz", "BJ": "bj"}


def normalize_ts_code(code: str, *, fallback_suffix: str | None = "SH") -> str:
    """将普通代码（如 ``920002``）或已带后缀代码规范为 ts_code（如 ``920002.BJ``）。"""
    value = str(code or "").strip().upper()
    if not value or "." in value:
        return value
    if value.startswith(("4", "8", "92")):
        return f"{value}.BJ"
    if value.startswith(("6", "9", "5")):
        return f"{value}.SH"
    if value.startswith(("0", "2", "3", "15", "16", "18")):
        return f"{value}.SZ"
    return f"{value}.{fallback_suffix}" if fallback_suffix else value


def market_prefix(code: str) -> str:
    """证券代码 → 行情市场前缀（``sh`` / ``sz`` / ``bj``）。

    全仓唯一真源：与 ``normalize_ts_code`` 同一套前缀规则（上交所 6/9/5、深交所 0/2/3/15/16/18、
    北交所 4/8/92），支持纯 6 位代码、带后缀（``600584.SH``）与带前缀（``sh600584``）。
    空串返回空串；未知前缀沿用 ``normalize_ts_code`` 默认兜底 → ``sh``。
    """
    raw = str(code or "").strip().lower()
    if not raw:
        return ""
    if len(raw) > 2 and raw[:2] in ("sh", "sz", "bj"):
        return raw[:2]
    suffix = normalize_ts_code(raw).rsplit(".", 1)[-1].upper()
    return _SUFFIX_TO_MARKET_PREFIX.get(suffix, "sh")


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
    return f"{market_prefix(value)}{base}"
