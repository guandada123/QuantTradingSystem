"""5-6 / A5：旧个股参数重优化评估脚本测试（离线合成数据，只读假设）。"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import evaluate_stock_params_reopt as esr  # noqa: E402


def _weekday_bars(start: str, n: int = 120, seed: int = 7) -> list[dict]:
    d = date.fromisoformat(f"{start[:4]}-{start[4:6]}-{start[6:8]}")
    dates: list[str] = []
    while len(dates) < n:
        if d.weekday() < 5:
            dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    x, px = seed, 10000
    out: list[dict] = []
    for i in range(n):
        x = (1103515245 * x + 12345) % 2147483648
        pct = (x % 61 - 30) / 1000.0
        px = max(500, int(px * (1 + pct)))
        o = px
        c = max(100, int(px * (1 + ((x // 61) % 41 - 20) / 1000.0)))
        out.append(
            {
                "trade_date": dates[i],
                "open": o / 100,
                "high": max(o, c) / 100 + 0.1,
                "low": min(o, c) / 100 - 0.1,
                "close": c / 100,
                "vol": 1_000_000 + (x % 500_000),
                "amount": 0.0,
            }
        )
    return out


def test_iter_param_grid_counts_and_validity():
    vwm_grid = esr.iter_param_grid(esr.VWM_GRID)
    assert len(vwm_grid) == 4 * 4 * 3
    assert all(esr._valid_grid_params("vwm", p) for p in vwm_grid)
    assert not esr._valid_grid_params("vwm", {"ma_fast": 20, "ma_slow": 20})
    assert not esr._valid_grid_params("vwm", {"ma_fast": 30, "ma_slow": 20})
    bbr_grid = esr.iter_param_grid(esr.BBR_GRID)
    assert len(bbr_grid) == 3 * 3 * 3 * 3
    assert all(esr._valid_grid_params("bollinger", p) for p in bbr_grid)


def test_extract_legacy_params():
    assert esr.extract_legacy_params(
        "vwm", {"ma_fast": 3, "ma_slow": 15, "vol_multiplier_buy": 0.8, "sharpe": 1.0}
    ) == {"ma_fast": 3, "ma_slow": 15, "vol_multiplier_buy": 0.8}
    assert esr.extract_legacy_params(
        "bollinger",
        {"strategy": "bollinger", "params": {"period": 20, "std_mult": 1.8}},
    ) == {"period": 20, "std_mult": 1.8}
    assert esr.extract_legacy_params("vwm", {}) == {}
    assert esr.extract_legacy_params("bollinger", {"period": 20}) == {"period": 20}
    assert esr.extract_legacy_params("other", {"a": 1}) == {}


def test_reopt_verdict_rules():
    assert esr.reopt_verdict(0, 0, 0, None, None) == "no_data"
    assert esr.reopt_verdict(10, 8, 7, 0.05, 0.02) == "reopt_candidate_needs_manual_review"
    assert (
        esr.reopt_verdict(10, 8, 2, 0.01, 0.02)
        == "in_sample_gain_fails_out_of_sample_do_not_replace"
    )
    assert esr.reopt_verdict(10, 2, 2, 0.01, 0.02) == "no_clear_evidence_keep_legacy_unverified"
    # 样本外胜率够但均值没赢：仍不算候选
    assert esr.reopt_verdict(10, 8, 7, 0.01, 0.02) == "no_clear_evidence_keep_legacy_unverified"


def test_evaluate_strategy_reopt_with_small_grid():
    bars = _weekday_bars("20230103", 120, seed=7) + _weekday_bars("20240102", 120, seed=11)
    stock_params = {"TEST.SZ": {"ma_fast": 5, "ma_slow": 20, "vol_multiplier_buy": 1.0}}
    grid = {"ma_fast": (5, 10), "ma_slow": (20,), "vol_multiplier_buy": (1.0,)}
    rep = esr.evaluate_strategy_reopt(
        "vwm", {"TEST.SZ": bars}, stock_params, grid, esr.DEFAULT_WINDOWS, 100000.0
    )
    assert rep["n_stocks_listed"] == 1
    assert rep["n_evaluated"] == 1
    assert rep["n_skipped"] == 0
    assert rep["n_grid_candidates"] == 2
    item = rep["items"][0]
    assert item["legacy_params"] == {"ma_fast": 5, "ma_slow": 20, "vol_multiplier_buy": 1.0}
    assert set(item["train"]) == {"legacy", "default", "best"}
    assert set(item["test"]) == {"legacy", "default", "best"}
    for split in ("train", "test"):
        for variant in ("legacy", "default", "best"):
            section = item[split][variant]
            assert "total_return" in section
            assert "jesse_score" in section
            assert "total_trades" in section
    assert item["best_grid_params"] in (
        {"ma_fast": 5, "ma_slow": 20, "vol_multiplier_buy": 1.0},
        {"ma_fast": 10, "ma_slow": 20, "vol_multiplier_buy": 1.0},
    )
    assert set(item["deltas"]) == {
        "train_best_vs_legacy",
        "train_legacy_vs_default",
        "test_best_vs_legacy",
        "test_legacy_vs_default",
    }
    assert rep["verdict"] in (
        "no_data",
        "reopt_candidate_needs_manual_review",
        "in_sample_gain_fails_out_of_sample_do_not_replace",
        "no_clear_evidence_keep_legacy_unverified",
    )

    report = esr.build_reopt_report(
        strategies=["vwm"],
        strategy_reports={"vwm": rep},
        windows=esr.DEFAULT_WINDOWS,
        initial_cash=100000.0,
        data_source="test",
        generated_at="2026-12-19T00:00:00Z",
    )
    assert report["no_auto_replace"] is True
    assert report["engine_semantics_version"] == "2.1"
    assert report["summary"]["vwm"]["n_evaluated"] == 1
    assert "不自动替换" in report["note"]
    md = esr.format_markdown(report)
    assert "旧个股参数重优化评估" in md
    assert "no_auto_replace" in md
    assert report["limitations"]


def test_evaluate_strategy_reopt_skips_missing_and_bad_bars():
    stock_params = {
        "MISS.SZ": {"ma_fast": 5, "ma_slow": 20, "vol_multiplier_buy": 1.0},
        "SHORT.SZ": {"ma_fast": 5, "ma_slow": 20, "vol_multiplier_buy": 1.0},
    }
    short_bars = _weekday_bars("20230103", 10, seed=3)
    rep = esr.evaluate_strategy_reopt(
        "vwm",
        {"SHORT.SZ": short_bars},
        stock_params,
        {"ma_fast": (5,), "ma_slow": (20,), "vol_multiplier_buy": (1.0,)},
        esr.DEFAULT_WINDOWS,
        100000.0,
    )
    assert rep["n_evaluated"] == 0
    assert rep["verdict"] == "no_data"
    reasons = {s["ts_code"]: s["reason"] for s in rep["skipped"]}
    assert reasons["MISS.SZ"].startswith("insufficient_train_bars")
    assert reasons["SHORT.SZ"].startswith("insufficient_train_bars")


def test_script_is_read_only_no_param_writes():
    src = esr._SCRIPT_PATH.read_text(encoding="utf-8")
    assert "no_auto_replace" in src
    assert "load_bars_from_db" in src
    assert "只读" in src
    for token in ("INSERT INTO", "UPDATE ", "DELETE FROM", ".commit("):
        assert token not in src
    # write_text 只用于报告输出（--output / --markdown-output）两处，不写参数文件
    assert src.count(".write_text(") == 2
