"""回测卡片两段榜单去重（2026-12-25）。

Top5 与「股票综合排名」前 5 常是同一批标的（同 seq/策略/夏普）；同集时第二段
只留一行指引，异集时照常两段都列（信息不丢）。
"""

from services.report_service import ReportService

SUMMARY = {
    "total_backtests": 10,
    "avg_sharpe": 1.0,
    "positive_strategies": 5,
    "wf_candidates": 10,
    "wf_passed": 3,
}
TOP = [
    {
        "ts_code": "600584.SH",
        "strategy": "macd",
        "sharpe": 1.2,
        "total_return": 5.0,
        "max_drawdown": -2,
        "win_rate": 60,
    }
]
SAME = [{"ts_code": "600584.SH", "best_strategy": "macd", "sharpe": 1.2, "return": 5.0}]
DIFF = [{"ts_code": "600519.SH", "best_strategy": "kdj", "sharpe": 2.2, "return": 6.0}]


def _card(ranking):
    svc = ReportService()
    svc._get_stock_name = lambda code: "测试股"
    return svc._format_feishu_card(SUMMARY, TOP, ranking, {}, "日报")


def test_same_set_collapses_second_list():
    text = str(_card(SAME))
    assert "不重复列出" in text
    assert "测试股(600584.SH)" in text  # Top5 仍在
    assert text.count("测试股(600584.SH)") == 1


def test_different_set_keeps_full_second_list():
    text = str(_card(DIFF))
    assert "不重复列出" not in text
    assert "600519.SH" in text and "kdj" in text


def test_changed_strategy_is_not_treated_as_duplicate():
    """同股票不同策略 → 不折叠（避免把不同结论抹平）"""
    other = [{"ts_code": "600584.SH", "best_strategy": "kdj", "sharpe": 1.2, "return": 5.0}]
    assert "不重复列出" not in str(_card(other))
