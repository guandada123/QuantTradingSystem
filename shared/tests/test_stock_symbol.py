"""shared/stock_symbol.normalize_ts_code 与 stock_name 后缀映射回归测试。"""

import pytest

from shared.stock_name import resolve_name
from shared.stock_symbol import market_prefix, normalize_ts_code, tencent_symbol


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("600519", "600519.SH"),
        ("688981", "688981.SH"),
        ("900901", "900901.SH"),
        ("510300", "510300.SH"),
        ("000001", "000001.SZ"),
        ("002594", "002594.SZ"),
        ("200002", "200002.SZ"),
        ("300750", "300750.SZ"),
        ("430047", "430047.BJ"),
        ("830799", "830799.BJ"),
        ("920002", "920002.BJ"),
        (" 920002 ", "920002.BJ"),
        ("600519.sh", "600519.SH"),
        ("920002.bj", "920002.BJ"),
        ("", ""),
    ],
)
def test_normalize_ts_code_prefixes(raw, expected):
    assert normalize_ts_code(raw) == expected


def test_normalize_ts_code_fallback_behavior():
    assert normalize_ts_code("X12345") == "X12345.SH"
    assert normalize_ts_code("X12345", fallback_suffix=None) == "X12345"
    assert normalize_ts_code("abc123", fallback_suffix="BJ") == "ABC123.BJ"


def test_stock_name_resolves_bse_920_code():
    assert resolve_name("920002.BJ")
    assert resolve_name("600519.SH")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("600519.SH", "sh600519"),
        ("600519", "sh600519"),
        ("sh600519", "sh600519"),
        ("600519.sh", "sh600519"),
        ("510300", "sh510300"),
        ("900901", "sh900901"),
        ("000001.SZ", "sz000001"),
        ("000001", "sz000001"),
        ("SZ000001", "sz000001"),
        ("200002", "sz200002"),
        ("159915", "sz159915"),
        ("300750", "sz300750"),
        ("588170", "sh588170"),
        ("920002.BJ", "bj920002"),
        ("920002", "bj920002"),
        ("BJ920002", "bj920002"),
        ("830799", "bj830799"),
        ("430047", "bj430047"),
        ("", ""),
    ],
)
def test_tencent_symbol_formats(raw, expected):
    assert tencent_symbol(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("600519.SH", "sh"),
        ("600519", "sh"),
        ("588170", "sh"),
        ("000001", "sz"),
        ("159915", "sz"),
        ("300750", "sz"),
        ("920002.BJ", "bj"),
        ("920002", "bj"),
        ("830799", "bj"),
        ("sh600519", "sh"),
        ("SZ000001", "sz"),
    ],
)
def test_market_prefix(raw, expected):
    assert market_prefix(raw) == expected
