"""月度收益聚合。"""

from __future__ import annotations


def calc_monthly_returns(equity_curve: list[dict]) -> list[dict]:
    """计算每月收益率

    将净值曲线按月聚合，计算每个自然月的收益率。

    Args:
        equity_curve: 每日净值列表 [{date, nav, ...}]

    Returns:
        月度收益列表 [{year, month, return}, ...]
    """
    if not equity_curve:
        return []

    monthly: dict[tuple[int, int], list[float]] = {}  # (year, month) -> [first_nav, last_nav]
    for dv in equity_curve:
        date_str = dv["date"]
        try:
            if len(date_str) == 8:  # YYYYMMDD
                year = int(date_str[:4])
                month = int(date_str[4:6])
            else:  # YYYY-MM-DD
                parts = date_str.split("-")
                year = int(parts[0])
                month = int(parts[1])
        except (ValueError, IndexError):
            continue

        key = (year, month)
        nav = dv["nav"]
        if key not in monthly:
            monthly[key] = [nav, nav]
        else:
            monthly[key][1] = nav

    results: list[dict] = []
    sorted_keys = sorted(monthly.keys())
    prev_nav = 1.0
    for key in sorted_keys:
        first_nav, last_nav = monthly[key]
        month_ret = (last_nav / prev_nav) - 1.0 if prev_nav > 0 else 0.0
        results.append({"year": key[0], "month": key[1], "return": round(month_ret, 6)})
        prev_nav = last_nav

    return results
