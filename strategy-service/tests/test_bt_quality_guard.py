"""5-4：bt_quality_guard 回测前体检测试。"""

from __future__ import annotations

from services.bt_quality_guard import QualityThresholds, check_backtest_data


def _bars(n: int = 30, vol: float = 1_000_000.0, step: float = 1.0) -> list[dict]:
    bars = []
    close = 10.0
    for idx in range(n):
        bars.append(
            {
                "trade_date": f"2026{1 + idx // 28:02d}{1 + idx % 28:02d}",
                "close": round(close, 4),
                "vol": vol,
            }
        )
        close += step
    return bars


def test_clean_data_passes():
    result = check_backtest_data({"000001.SZ": _bars()})
    assert result["ok"] is True
    assert result["action"] == "pass"
    assert result["blocked"] is False
    assert result["issue_count"] == 0
    assert result["codes_checked"] == 1
    assert result["bars_checked"] == 30


def test_non_positive_volume_is_blocking():
    bars = _bars()
    bars[10]["vol"] = 0
    bars[11]["volume"] = -5
    del bars[11]["vol"]
    result = check_backtest_data({"000001.SZ": bars})
    assert result["ok"] is False
    assert result["action"] == "block"
    assert result["blocked"] is True
    vol_issues = [i for i in result["issues"] if i["type"] == "non_positive_volume"]
    assert len(vol_issues) == 2
    assert {i["trade_date"] for i in vol_issues} == {bars[10]["trade_date"], bars[11]["trade_date"]}


def test_volume_collapse_detected_and_window_respected():
    bars = _bars(40)
    for bar in bars[-5:]:
        bar["vol"] = 50_000.0  # 近 5 日中位量 = 50k；前 20 日中位量 = 1M → 0.05 < 0.10
    result = check_backtest_data({"000001.SZ": bars})
    assert result["ok"] is False
    collapse = [i for i in result["issues"] if i["type"] == "volume_collapse"]
    assert len(collapse) == 1
    assert "0.050" in collapse[0]["detail"]

    # 数据长度不足 baseline+collapse 窗口 → 不判量能塌缩
    short = _bars(20)
    for bar in short[-5:]:
        bar["vol"] = 1_000.0
    assert check_backtest_data({"000001.SZ": short})["ok"] is True


def test_extreme_daily_move_threshold_and_allow_dates():
    bars = _bars(5)
    bars[2]["close"] = round(bars[1]["close"] * 1.35, 4)  # +35% > 32%
    result = check_backtest_data({"000001.SZ": bars})
    assert result["ok"] is False
    extremes = [i for i in result["issues"] if i["type"] == "extreme_daily_move"]
    assert len(extremes) == 1
    assert extremes[0]["trade_date"] == bars[2]["trade_date"]

    # 30% 不触发（最宽 30% + 2% 容差 = 32%）
    ok_bars = _bars(5)
    ok_bars[2]["close"] = round(ok_bars[1]["close"] * 1.30, 4)
    assert check_backtest_data({"000001.SZ": ok_bars})["ok"] is True

    allowed = check_backtest_data({"000001.SZ": bars}, allow_extreme_dates={bars[2]["trade_date"]})
    assert allowed["ok"] is True

    custom = check_backtest_data(
        {"000001.SZ": ok_bars}, thresholds=QualityThresholds(max_abs_daily_return=0.20)
    )
    assert custom["ok"] is False


def test_block_false_returns_warn_and_empty_input_safe():
    bars = _bars()
    bars[3]["vol"] = 0
    warn = check_backtest_data({"000001.SZ": bars}, block=False)
    assert warn["ok"] is False
    assert warn["action"] == "warn"
    assert warn["blocked"] is False

    empty = check_backtest_data({})
    assert empty["ok"] is True
    assert empty["action"] == "pass"
    assert empty["codes_checked"] == 0
    assert check_backtest_data({"000001.SZ": []})["ok"] is True
