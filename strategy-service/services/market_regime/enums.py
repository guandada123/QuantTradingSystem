"""市场状态枚举。"""

import enum


class Regime(enum.Enum):
    """市场状态四档（v2.1 新增 TRANSITION 过渡态）"""

    BULL = "bull"  # 牛市 — 全仓
    OSCILLATE = "oscillate"  # 震荡 — 半仓
    BEAR = "bear"  # 熊市 — 25%仓或空仓
    TRANSITION = "transition"  # 过渡态 — 快/慢窗口分歧，半仓谨慎
