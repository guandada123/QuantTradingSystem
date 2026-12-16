"""shared/stock_symbol.market_prefix 回归（disc-20261204-01）。

2026-12-03 事故：沪市 ETF（5 开头，588170 科创半导）被二元前缀「6 开头→sh 否则→sz」
误判为 sz → ATR/target 全缺失、风控静默失效。修复：前缀判定统一到
``shared.stock_symbol.market_prefix`` 单一真源（5→SH，深市 15/16/18→SZ），
execution-service / scripts 的 5 处内联全部改调用它。

负控（本轮实测）：把 market_prefix 改回二元口径（只认 6 开头→sh 否则 sz）时，
test_five_cases 的 588170 用例必须红（期望 sh、实际 sz）。
"""

from __future__ import annotations

import pytest

from shared.stock_symbol import market_prefix, normalize_ts_code

# 五例：事故本体 + 三类反例（防「5 开头一律 sh」或「6 开头才 sh」式过度泛化）
FIVE_CASES = [
    ("588170", "sh"),  # 沪市科创 ETF（5 开头，用户实盘持仓；事故本体）
    ("600584", "sh"),  # 沪市主板
    ("002185", "sz"),  # 深市主板
    ("159915", "sz"),  # 深市 ETF（1 开头）
    ("300750", "sz"),  # 创业板
]


@pytest.mark.parametrize(("code", "expected"), FIVE_CASES)
def test_five_cases(code: str, expected: str) -> None:
    assert market_prefix(code) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("510300", "sh"),  # 沪市 ETF（5 开头，非 588 段）
        ("688981", "sh"),  # 科创板
        ("000001", "sz"),
        ("161725", "sz"),  # 深市 LOF（16 开头）
        ("430047", "bj"),  # 北交所
        ("920002", "bj"),
        ("600584.SH", "sh"),  # 已带后缀
        ("159915.SZ", "sz"),
        ("sh600584", "sh"),  # 已带前缀
        ("sz002185", "sz"),
        ("", ""),
    ],
)
def test_more_prefixes(code: str, expected: str) -> None:
    assert market_prefix(code) == expected


def test_normalize_ts_code_etf_support() -> None:
    """深市 ETF 15/16/18 不再落未知兜底 SH；沪市 5 开头维持 SH。"""
    assert normalize_ts_code("588170") == "588170.SH"
    assert normalize_ts_code("159915") == "159915.SZ"
    assert normalize_ts_code("161725") == "161725.SZ"
    assert normalize_ts_code("600584") == "600584.SH"
    assert normalize_ts_code("002185") == "002185.SZ"


def test_refresh_stock_names_reuses_single_source() -> None:
    """refresh_stock_names.market_prefix 必须就是同一实现（不许留第二份拷贝）。"""
    from shared import refresh_stock_names as rsn

    assert rsn.market_prefix is market_prefix
    assert rsn.market_prefix("588170") == "sh"
    assert rsn.market_prefix("159915") == "sz"


def test_old_binary_rule_would_fail_588170() -> None:
    """负控留证：旧二元口径在 588170 上给出 sz，与期望 sh 不符 → 旧实现必被用例打红。"""

    def old_rule(c: str) -> str:
        return "sh" if c.startswith("6") else "sz"

    assert old_rule("588170") == "sz"
    assert old_rule("588170") != market_prefix("588170")
    # 旧口径在五例里恰好只错 588170 一例（事故本体）—— 其余四例它碰巧都对，
    # 所以验证「改回二元口径必红」不能只看总数，必须看 588170 这一条。
    failed = [c for c, exp in FIVE_CASES if old_rule(c) != exp]
    assert failed == ["588170"]
