"""4-1：trust_score（0–100）+ 涨跌停边界校验 + 原始/前复权收益率交叉回归测试。"""

from __future__ import annotations

import pytest
from services.data_trust import (
    check_limit_boundary,
    cross_check_returns,
    evaluate_data_trust,
    limit_prices,
    price_limit_ratio,
)


def _bars_from_closes(closes: list[float], *, with_pre_close: bool = True) -> list[dict]:
    dates = [f"202612{idx + 1:02d}" for idx in range(len(closes))]
    bars = []
    for idx, close in enumerate(closes):
        bar = {
            "trade_date": dates[idx],
            "open": close,
            "high": close,
            "low": close,
            "close": close,
        }
        if with_pre_close and idx > 0:
            bar["pre_close"] = closes[idx - 1]
        bars.append(bar)
    return bars


def test_price_limit_ratio_by_board():
    assert price_limit_ratio("600519.SH") == 0.10
    assert price_limit_ratio("000001.SZ") == 0.10
    assert price_limit_ratio("300750.SZ") == 0.20
    assert price_limit_ratio("301236.SZ") == 0.20
    assert price_limit_ratio("688981.SH") == 0.20
    assert price_limit_ratio("830799.BJ") == 0.30
    assert price_limit_ratio("430047.BJ") == 0.30
    assert price_limit_ratio("920001.BJ") == 0.30
    assert price_limit_ratio("600519.SH", is_st=True) == 0.05
    assert price_limit_ratio("300750.SZ", is_st=True) == 0.05
    assert price_limit_ratio("600519.SH", no_limit=True) is None


def test_limit_prices_rounding_half_up():
    assert limit_prices(10.0, 0.10) == (11.0, 9.0)
    assert limit_prices(12.34, 0.10) == (13.57, 11.11)
    assert limit_prices(10.05, 0.10) == (11.06, 9.05)
    assert limit_prices(10.0, 0.20) == (12.0, 8.0)
    assert limit_prices(10.0, 0.05) == (10.5, 9.5)


def test_check_limit_boundary_violations_and_tolerance():
    bars = [
        {
            "trade_date": "20261201",
            "pre_close": 10.0,
            "open": 10.0,
            "high": 10.0,
            "low": 10.0,
            "close": 10.0,
        },
        {
            "trade_date": "20261202",
            "pre_close": 10.0,
            "open": 10.0,
            "high": 11.05,
            "low": 10.0,
            "close": 11.05,
        },
        {
            "trade_date": "20261203",
            "pre_close": 10.0,
            "open": 9.0,
            "high": 9.5,
            "low": 8.98,
            "close": 9.2,
        },
        {
            "trade_date": "20261204",
            "pre_close": 10.0,
            "open": 10.0,
            "high": 11.005,
            "low": 9.0,
            "close": 10.0,
        },
    ]
    result = check_limit_boundary(bars, ts_code="600519.SH")
    assert result["ratio"] == 0.10
    assert result["violation_count"] == 3
    fields = {(v["trade_date"], v["field"], v["limit"]) for v in result["violations"]}
    assert ("20261202", "high", "upper") in fields
    assert ("20261202", "close", "upper") in fields
    assert ("20261203", "low", "lower") in fields
    # 11.005 在容差 0.01 内（上限 11.0 + 0.01），不报
    assert all(v["trade_date"] != "20261204" for v in result["violations"])


def test_limit_boundary_board_st_and_skip_dates():
    chinext = [
        {
            "trade_date": "20261202",
            "pre_close": 10.0,
            "open": 11.0,
            "high": 11.9,
            "low": 10.5,
            "close": 11.9,
        },
        {
            "trade_date": "20261203",
            "pre_close": 10.0,
            "open": 11.0,
            "high": 12.1,
            "low": 10.5,
            "close": 11.5,
        },
    ]
    res = check_limit_boundary(chinext, ts_code="300750.SZ")
    assert res["ratio"] == 0.20
    assert res["violation_count"] == 1  # 仅 high=12.1 越过 upper=12.0
    assert {v["field"] for v in res["violations"]} == {"high"}

    st_bars = [
        {
            "trade_date": "20261202",
            "pre_close": 10.0,
            "open": 10.0,
            "high": 10.6,
            "low": 10.0,
            "close": 10.3,
        }
    ]
    st_res = check_limit_boundary(st_bars, ts_code="600519.SH", is_st=True)
    assert st_res["ratio"] == 0.05
    assert st_res["violation_count"] == 1

    skipped = check_limit_boundary(
        [
            {
                "trade_date": "20261202",
                "pre_close": 10.0,
                "open": 10.0,
                "high": 15.0,
                "low": 10.0,
                "close": 12.0,
            }
        ],
        ts_code="600519.SH",
        skip_dates={"20261202"},
    )
    assert skipped["violation_count"] == 0
    assert skipped["skipped_dates"] == ["20261202"]

    no_limit = check_limit_boundary(
        [
            {
                "trade_date": "20261202",
                "pre_close": 10.0,
                "open": 10.0,
                "high": 15.0,
                "low": 10.0,
                "close": 12.0,
            }
        ],
        ts_code="600519.SH",
        no_limit=True,
    )
    assert no_limit["ratio"] is None and no_limit["violation_count"] == 0


def test_clean_series_accepts_with_score_100():
    bars = _bars_from_closes([10.0, 10.2, 10.1, 10.3])
    result = evaluate_data_trust(
        bars, ts_code="000001.SZ", compare_bars=_bars_from_closes([10.0, 10.2, 10.1, 10.3])
    )
    assert result["trust_score"] == 100
    assert result["action"] == "accept"
    assert result["blocked"] is False
    assert result["deductions"] == []
    assert result["cross_check"]["compared"] == 3
    assert result["cross_check"]["max_gap"] == 0.0


def test_price_integrity_hard_blocks():
    bad = _bars_from_closes([10.0, 0.0, 10.2])
    result = evaluate_data_trust(bad, ts_code="000001.SZ")
    assert result["blocked"] is True
    assert result["action"] == "reject"
    assert any(d["rule"] == "price_integrity" for d in result["deductions"])
    # 100 - 40(price_integrity) - 10(missing_compare) = 50
    expected = max(0, 100 - sum(d["points"] for d in result["deductions"]))
    assert result["trust_score"] == expected

    sentinel = _bars_from_closes([10.0, 9999.0])
    res_sentinel = evaluate_data_trust(sentinel, ts_code="000001.SZ")
    assert res_sentinel["blocked"] is True

    reversed_bar = [
        {"trade_date": "20261201", "open": 10.0, "high": 9.0, "low": 10.5, "close": 10.0}
    ]
    res_rev = evaluate_data_trust(reversed_bar, ts_code="000001.SZ")
    assert res_rev["blocked"] is True


def test_limit_boundary_violation_blocks():
    bars = _bars_from_closes(
        [10.0, 10.5, 11.3]
    )  # 11.3/10.5 = +7.6% ok? wait pre_close 10.5 upper 11.55 ok
    bars.append(
        {
            "trade_date": "20261204",
            "pre_close": 11.3,
            "open": 12.6,
            "high": 12.6,
            "low": 11.5,
            "close": 12.0,
        }
    )  # 12.6 > 11.3*1.1=12.43
    result = evaluate_data_trust(bars, ts_code="000001.SZ")
    assert result["blocked"] is True
    assert result["action"] == "reject"
    assert any(d["rule"] == "limit_boundary" for d in result["deductions"])
    assert result["limit_boundary"]["violation_count"] >= 1


def test_cross_check_moderate_gap_deducts_without_block():
    raw = _bars_from_closes([10.0, 10.1, 10.2, 10.3])
    qfq = _bars_from_closes([10.0, 10.1, 10.4, 10.3])
    cross = cross_check_returns(raw, qfq)
    assert cross["compared"] == 3
    assert cross["gap_days"] == 2
    assert cross["extreme_days"] == 0
    assert cross["max_gap"] > 0.005

    result = evaluate_data_trust(raw, ts_code="000001.SZ", compare_bars=qfq)
    assert result["blocked"] is False
    assert result["action"] == "warn"
    assert result["trust_score"] == 80
    assert any(d["rule"] == "return_cross_gap" and d["points"] == 20 for d in result["deductions"])


def test_cross_check_extreme_gap_blocks():
    raw = _bars_from_closes([10.0, 10.2, 10.4])
    broken = _bars_from_closes([10.0, 10.2, 20.0])
    result = evaluate_data_trust(raw, ts_code="000001.SZ", compare_bars=broken)
    assert result["blocked"] is True
    assert result["action"] == "reject"
    assert result["cross_check"]["extreme_days"] == 1
    assert any(d["rule"] == "return_cross_extreme" for d in result["deductions"])


def test_missing_compare_and_short_series():
    bars = _bars_from_closes([10.0, 10.1, 10.2])
    no_compare = evaluate_data_trust(bars, ts_code="000001.SZ")
    assert no_compare["blocked"] is False
    assert no_compare["trust_score"] == 90
    assert no_compare["action"] == "accept"
    assert any(d["rule"] == "missing_compare" for d in no_compare["deductions"])

    one_bar = evaluate_data_trust(_bars_from_closes([10.0]), ts_code="000001.SZ")
    assert one_bar["trust_score"] == 80
    assert one_bar["action"] == "warn"
    assert {d["rule"] for d in one_bar["deductions"]} == {"missing_compare", "insufficient_bars"}

    too_short_compare = evaluate_data_trust(
        bars, ts_code="000001.SZ", compare_bars=_bars_from_closes([10.0, 10.1])
    )
    assert too_short_compare["cross_check"]["compared"] == 1
    assert any(d["rule"] == "missing_compare" for d in too_short_compare["deductions"])


def test_multiple_violations_accumulate_and_explain():
    bars = [
        {"trade_date": "20261201", "open": 10.0, "high": 10.0, "low": 10.0, "close": 0.0},
        {
            "trade_date": "20261202",
            "pre_close": 10.0,
            "open": 10.0,
            "high": 12.0,
            "low": 10.0,
            "close": 11.5,
        },
    ]
    result = evaluate_data_trust(bars, ts_code="000001.SZ")
    rules = {d["rule"] for d in result["deductions"]}
    assert {"price_integrity", "limit_boundary"} <= rules
    assert result["blocked"] is True
    assert result["action"] == "reject"
    expected = max(0, 100 - sum(d["points"] for d in result["deductions"]))
    assert result["trust_score"] == expected
    assert expected <= 30
    assert "price_integrity" in result["explanation"]
    assert result["rules"]["deduction_points"]["price_integrity"] == 40


@pytest.mark.parametrize(
    ("closes", "expect_action"),
    [
        ([10.0, 10.1, 10.2], "accept"),
    ],
)
def test_accept_threshold_boundaries(closes, expect_action):
    result = evaluate_data_trust(
        _bars_from_closes(closes),
        ts_code="000001.SZ",
        compare_bars=_bars_from_closes(closes),
    )
    assert result["action"] == expect_action
    assert result["trust_score"] >= 85
