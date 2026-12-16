"""DataService 行情校验辅助。"""

from typing import Any


def _close_is_usable(bar: dict[str, Any]) -> bool:
    """close 是否为可用于收益计算的正数（ADR 007 观测态用）。

    只回答「能不能算收益」，不做拦截 —— `price_sanity.bar_problems` 有意放行缺字段的 bar
    （不同数据源字段不全），这里也只是**观测**它是否发生。
    """
    raw = bar.get("close")
    if raw is None:
        return False
    try:
        # 走 str 中转：既满足类型检查（float 不收 None），又天然处理 "--"/"" 这类占位写法
        return float(str(raw)) > 0
    except (TypeError, ValueError):
        return False
