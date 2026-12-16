"""shared/stock_symbol.normalize_ts_code 与 stock_name 后缀映射回归测试。"""

import pytest

from shared.stock_name import resolve_name
from shared.stock_symbol import normalize_ts_code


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
