"""MarketRegimeFilter 判定 mixin：市场状态判定、仓位系数、斜率与状态报告。"""

from __future__ import annotations

import math

from .contracts import _MarketRegimeFilterContract
from .enums import Regime
from .indicators import _calc_adx, _calc_roc, _calc_sma


class _ClassifierMixin(_MarketRegimeFilterContract):
    """市场状态判定、仓位系数、斜率与状态报告"""

    # -----------------------------------------------------------
    # 核心判定
    # -----------------------------------------------------------

    def classify(
        self,
        closes: list[float],
        highs: list[float] | None = None,
        lows: list[float] | None = None,
        volumes: list[float] | None = None,
    ) -> Regime:
        """判定市场状态

        Args:
            closes: 收盘价序列（必须）
            highs: 最高价序列（ADX 判定需要，可省略）
            lows: 最低价序列（ADX 判定需要，可省略）
            volumes: 成交量序列（可选，用于辅助确认）

        Returns:
            当前市场状态 Regime 枚举
        """
        n = len(closes)
        if n < max(self.ma_slow, self.adx_period * 2) + 5:
            return Regime.OSCILLATE  # 数据不足，保守处理

        # ---- Step 1: 趋势方向判定 ----
        ma_fast = _calc_sma(closes, self.ma_fast)
        ma_slow = _calc_sma(closes, self.ma_slow)

        fast_val = ma_fast[-1] if not math.isnan(ma_fast[-1]) else closes[-1]
        slow_val = ma_slow[-1] if not math.isnan(ma_slow[-1]) else closes[-1]

        # MA 斜率（用最后 5 根 bar 的均值变化）
        fast_slope = self._calc_slope(ma_fast, 5)
        slow_slope = self._calc_slope(ma_slow, 5)

        # ---- Step 2: 趋势强度判定 ----
        if highs and lows:
            adx_values = _calc_adx(highs, lows, closes, self.adx_period)
            adx_val = adx_values[-1] if not math.isnan(adx_values[-1]) else 0.0
        else:
            adx_val = 0.0

        # ---- Step 3: 动量确认 ----
        roc = _calc_roc(closes, self.roc_period)
        roc_val = roc[-1] if not math.isnan(roc[-1]) else 0.0

        # 缓存中间值（供调试查看）
        self._last_ma_fast_val = fast_val
        self._last_ma_slow_val = slow_val
        self._last_adx_val = adx_val

        # ---- 综合判定 ----
        # 牛市条件（全部满足）：
        #   1. MA50 > MA200
        #   2. MA50 斜率 > 0（短期上升）
        #   3. ADX > 阈值 或 ROC > 阈值（趋势确认）
        if (
            fast_val > slow_val
            and fast_slope > 0
            and (adx_val > self.adx_threshold or roc_val > self.roc_bull_threshold)
        ):
            self._last_regime = Regime.BULL
            self._last_position_mult = 1.0
            return Regime.BULL

        # 熊市条件（全部满足）：
        #   1. MA50 < MA200
        #   2. MA50 斜率 < 0（短期下降）
        #   3. ROC < 阈值（动量衰竭）
        if fast_val < slow_val and fast_slope < 0 and roc_val < self.roc_bear_threshold:
            self._last_regime = Regime.BEAR
            self._last_position_mult = 0.25
            return Regime.BEAR

        # 其余归为震荡
        self._last_regime = Regime.OSCILLATE
        self._last_position_mult = 0.5
        return Regime.OSCILLATE

    def classify_fast(
        self,
        closes: list[float],
        highs: list[float] | None = None,
        lows: list[float] | None = None,
    ) -> Regime:
        """快速模式判定（EMA20/60 — v2.1 新增）

        用于补充慢速 MA50/200 的滞后问题。当快速模式与慢速模式结论冲突时，
        输出 TRANSITION 过渡态。
        """
        slow_result = self.classify(closes, highs, lows)

        n = len(closes)
        if n < 65:
            return slow_result  # 数据不足以跑快速窗口

        # 快速窗口：EMA20 vs EMA60
        ema20 = _calc_sma(closes, 20)  # 用 SMA 近似 EMA（够用）
        ema60 = _calc_sma(closes, 60)

        ema20_val = ema20[-1] if not math.isnan(ema20[-1]) else closes[-1]
        ema60_val = ema60[-1] if not math.isnan(ema60[-1]) else closes[-1]
        ema20_slope = self._calc_slope(ema20, 3)

        # 快速牛：EMA20 > EMA60 + 短线上扬
        fast_bull = ema20_val > ema60_val and ema20_slope > 0
        # 快速熊：EMA20 < EMA60 + 短线下行
        fast_bear = ema20_val < ema60_val and ema20_slope < 0

        # 过渡态检测：慢速窗口信号与快速窗口相反
        if slow_result == Regime.BULL and fast_bear:
            self._last_regime = Regime.TRANSITION
            self._last_position_mult = 0.4
            return Regime.TRANSITION
        if slow_result == Regime.BEAR and fast_bull:
            self._last_regime = Regime.TRANSITION
            self._last_position_mult = 0.4
            return Regime.TRANSITION

        return slow_result

    # -----------------------------------------------------------
    # 仓位系数
    # -----------------------------------------------------------

    @staticmethod
    def get_position_mult(regime: Regime) -> float:
        """根据市场状态获取仓位系数"""
        return {
            Regime.BULL: 1.0,
            Regime.OSCILLATE: 0.5,
            Regime.BEAR: 0.25,
            Regime.TRANSITION: 0.4,  # 过渡态：快慢窗口分歧，略低于震荡
        }.get(regime, 0.5)

    # -----------------------------------------------------------
    # 辅助方法
    # -----------------------------------------------------------

    @staticmethod
    def _calc_slope(series: list[float], window: int = 5) -> float:
        """计算序列最近 window 个有效值的斜率（简单线性回归）"""
        valid = [(i, v) for i, v in enumerate(series) if not math.isnan(v)]
        if len(valid) < window:
            return 0.0
        recent = valid[-window:]
        x_vals = [p[0] for p in recent]
        y_vals = [p[1] for p in recent]
        n = len(x_vals)
        if n < 2:
            return 0.0
        x_mean = sum(x_vals) / n
        y_mean = sum(y_vals) / n
        num = sum((x - x_mean) * (y - y_mean) for x, y in zip(x_vals, y_vals))
        den = sum((x - x_mean) ** 2 for x in x_vals)
        return num / den if den != 0 else 0.0

    # -----------------------------------------------------------
    # 报告
    # -----------------------------------------------------------

    def get_last_state(self) -> dict:
        """获取最近一次判定的详细信息"""
        return {
            "regime": self._last_regime.value,
            "position_mult": self._last_position_mult,
            "ma_fast": round(self._last_ma_fast_val, 2)
            if not math.isnan(self._last_ma_fast_val)
            else None,
            "ma_slow": round(self._last_ma_slow_val, 2)
            if not math.isnan(self._last_ma_slow_val)
            else None,
            "adx": round(self._last_adx_val, 2) if not math.isnan(self._last_adx_val) else None,
        }
