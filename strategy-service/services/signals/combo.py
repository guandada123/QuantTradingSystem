"""组合策略信号：combo-vwm-bbr（VWM + BBR 加权投票）。"""

from __future__ import annotations

from .oscillator import _signal_bollinger
from .volume import _signal_vwm


def _signal_combo_vwm_bbr(df_data: list[dict], params: dict) -> list[int]:
    """VWM + BBR 组合策略信号

    核心思路：趋势跟踪（VWM）与均值回归（BBR）互补。
      同向 → 强信号（全力）
      冲突 → VWM 主导（趋势信号权重更高）
      反向 → BBR 贡献减半（卖出是止盈而非看空）

    合并规则：
      VWM 信号: +vwm_weight (BUY), -vwm_weight (SELL), 0 (HOLD)
      BBR BUY:  +bbr_weight
      BBR SELL: -bbr_weight * bbr_sell_factor（默认 0.3，止盈信号弱于趋势信号）
      BBR HOLD:  0

      Score = VWM + BBR
      >  buy_threshold  → BUY
      <  sell_threshold → SELL
      其他 → HOLD
    """
    vwm_weight = params.get("vwm_weight", 0.6)
    bbr_weight = params.get("bbr_weight", 0.4)
    # 2026-12-17 文档修正：原 docstring 写「默认 0.5」与代码 0.3 不一致；
    # 以代码/param_grids（0.2/0.3/0.5, 实盘默认 0.3）为准，仅修文档不改数值。
    bbr_sell_factor = params.get("bbr_sell_factor", 0.3)  # BBR 卖出贡献打折（非减半）
    buy_threshold = params.get("buy_threshold", 0.25)
    sell_threshold = params.get("sell_threshold", -0.25)

    # 提取 VWM 和 BBR 的独立参数
    vwm_p = params.get("vwm_params", {})
    bbr_p = params.get("bbr_params", {})

    # 分别计算两份信号
    closes = [float(d["close"]) for d in df_data]
    volumes = [float(d.get("vol", 0)) for d in df_data]
    n = len(closes)

    vwm_sig = _signal_vwm(closes, volumes, vwm_p)
    bbr_sig = _signal_bollinger(closes, bbr_p)

    # 截齐长度
    min_n = min(n, len(vwm_sig), len(bbr_sig))
    signals: list[int] = [0] * min_n

    for i in range(min_n):
        # BBR 卖出贡献减半（BBR 卖出是中轨止盈，不是强烈看空）
        effective_bbr = bbr_weight * (
            bbr_sig[i] if bbr_sig[i] >= 0 else -abs(bbr_sig[i]) * bbr_sell_factor
        )
        score = vwm_weight * vwm_sig[i] + effective_bbr
        if score >= buy_threshold:
            signals[i] = 1
        elif score <= sell_threshold:
            signals[i] = -1

    return signals
