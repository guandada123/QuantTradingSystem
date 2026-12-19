"""5-2：预测准确度审计（涨停事件 T+1/T+3 净均值）测试。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from services.prediction_audit import (
    DEFAULT_ROUND_TRIP_COST_PCT,
    audit_limit_up_events,
    limit_up_threshold,
)


def _dates(n: int) -> list[str]:
    return [f"2026{1 + idx // 28:02d}{1 + idx % 28:02d}" for idx in range(n)]


def _bars(closes: list[float]) -> list[dict]:
    return [
        {"trade_date": day, "close": close}
        for day, close in zip(_dates(len(closes)), closes, strict=True)
    ]


def _negative_pattern(n_events: int = 35) -> list[float]:
    """每次涨停后 T+1 -5%、T+3 约 -6% 的 4 bar 循环。"""
    closes = [10.0]
    base = 10.0
    for _ in range(n_events):
        event = base * 1.10
        closes.extend([event, event * 0.95, event * 0.941, event * 0.94])
        base = event * 0.94
    return closes


def _positive_pattern(n_events: int = 35) -> list[float]:
    """每次涨停后 T+1 +1% 的 2 bar 循环（T+3 亦为正）。"""
    closes = [10.0]
    base = 10.0
    for _ in range(n_events):
        event = base * 1.10
        closes.extend([event, event * 1.01])
        base = event * 1.01
    return closes


def test_limit_up_threshold_by_board():
    assert limit_up_threshold("600519.SH") == 0.095
    assert limit_up_threshold("000001.SZ") == 0.095
    assert limit_up_threshold("300750.SZ") == 0.195
    assert limit_up_threshold("688981.SH") == 0.195
    assert limit_up_threshold("830799.BJ") == 0.295


def test_negative_forward_returns_explicitly_not_support_positive():
    report = audit_limit_up_events({"000001.SZ": _bars(_negative_pattern())})
    assert report["events_total"] == 35
    assert report["supports_positive_prediction"] is False
    assert "不支持正预测" in report["overall_verdict"]
    for key in ("T+1", "T+3"):
        stats = report["per_horizon"][key]
        assert stats["n"] >= 30
        assert stats["raw_mean"] < 0
        assert stats["net_mean"] < stats["raw_mean"]
        assert "不支持正预测" in stats["verdict"]
    assert "事后统计" in report["sample_note"]
    assert report["limitations"]


def test_low_sample_only_reports_n_and_does_not_conclude():
    report = audit_limit_up_events({"000001.SZ": _bars(_positive_pattern(2))})
    assert report["events_total"] == 2
    assert report["supports_positive_prediction"] is False
    assert "样本不足" in report["overall_verdict"]
    assert "不支持正预测" in report["overall_verdict"]
    stats = report["per_horizon"]["T+1"]
    assert stats["n"] == 2
    assert "样本不足（n=2 < 30）" in stats["verdict"]


def test_strong_in_sample_positive_is_labelled_unverified():
    report = audit_limit_up_events({"000001.SZ": _bars(_positive_pattern(35))})
    assert report["events_total"] == 35
    assert report["supports_positive_prediction"] is True
    assert "不支持正预测" not in report["overall_verdict"]
    assert "未经前瞻验证" in report["overall_verdict"]
    stats = report["per_horizon"]["T+1"]
    assert stats["n"] >= 30
    assert stats["raw_mean"] > 0
    assert stats["net_mean"] == round(stats["raw_mean"] - DEFAULT_ROUND_TRIP_COST_PCT, 6)
    assert stats["ci95_net"][0] > 0 or stats["supports_positive_prediction"] is True


def test_cost_can_turn_positive_raw_into_negative_net():
    # 涨停后每次 +0.2%（低于默认往返成本 0.35%）→ raw>0 但 net<0 → 不支持正预测
    closes = [10.0]
    base = 10.0
    for _ in range(35):
        event = base * 1.10
        closes.extend([event, event * 1.002])
        base = event * 1.002
    report = audit_limit_up_events({"000001.SZ": _bars(closes)})
    stats = report["per_horizon"]["T+1"]
    assert stats["raw_mean"] > 0
    assert stats["net_mean"] < 0
    assert stats["supports_positive_prediction"] is False
    assert "不支持正预测" in stats["verdict"]

    no_cost = audit_limit_up_events({"000001.SZ": _bars(closes)}, round_trip_cost_pct=0.0)
    assert no_cost["per_horizon"]["T+1"]["net_mean"] == no_cost["per_horizon"]["T+1"]["raw_mean"]
    assert no_cost["per_horizon"]["T+1"]["supports_positive_prediction"] is True


def test_board_threshold_20pct_and_insufficient_future_bars():
    # 10% 涨幅对创业板不是涨停；+20% 才是
    closes = [10.0, 11.0, 13.2, 13.5]
    report = audit_limit_up_events({"300750.SZ": _bars(closes)})
    assert report["events_total"] == 1  # 仅 13.2/11.0-1=20% 命中
    assert report["per_horizon"]["T+1"]["n"] == 1
    assert report["per_horizon"]["T+3"]["n"] == 0
    assert report["per_horizon"]["T+3"]["events_skipped_insufficient_future"] == 1
    assert "样本不足" in report["per_horizon"]["T+3"]["verdict"]


def test_script_input_mode_writes_report(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "audit_prediction_accuracy.py"
    spec = importlib.util.spec_from_file_location("audit_prediction_accuracy_script", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    inputs = tmp_path / "bars.json"
    inputs.write_text(
        json.dumps({"000001.SZ": _bars(_negative_pattern())}, ensure_ascii=False),
        encoding="utf-8",
    )
    out = tmp_path / "report.json"
    rc = module.main(["--input", str(inputs), "--output", str(out)])
    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["events_total"] == 35
    assert "不支持正预测" in report["overall_verdict"]
    assert set(report["per_horizon"]) == {"T+1", "T+3"}
    assert "事后统计" in report["sample_note"]
