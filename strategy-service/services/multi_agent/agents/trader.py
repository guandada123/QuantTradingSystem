"""多智能体协作框架 — 交易员智能体（最终决策者）

从 agents.py 拆分而来：Trader。
导入路径仍为 services.multi_agent.agents。
"""

import logging
from datetime import datetime
from typing import Any

from ..base import BaseAgent
from ..models import AnalysiResult, DebateArgument, TradingDecision

logger = logging.getLogger("services.multi_agent.agents")


# ============================================
# 交易员智能体（最终决策者）
# ============================================


class Trader(BaseAgent):
    """交易员智能体（最终决策者）"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("交易员", model_scheduler, ai_client)
        self.stop_loss_ratio = 0.08
        self.take_profit_ratio = 0.30

    def make_decision(
        self,
        ts_code: str,
        analysis_results: list[AnalysiResult],
        debate_arguments: list[DebateArgument],
        risk_assessment: dict[str, Any],
    ) -> TradingDecision:
        """
        综合所有分析和辩论，做出最终交易决策
        """
        logger.info(f"{self.name}正在为{ts_code}做出最终交易决策")

        # 1. 汇总所有分析结果
        bull_confidence = 0.0
        bear_confidence = 0.0
        buy_signals = 0
        sell_signals = 0
        hold_signals = 0

        for result in analysis_results:
            if result.signal == "BUY":
                buy_signals += 1
                bull_confidence += result.confidence
            elif result.signal == "SELL":
                sell_signals += 1
                bear_confidence += result.confidence
            else:
                hold_signals += 1

        # 2. 分析辩论论点
        for argument in debate_arguments:
            if argument.stance == "BULL":
                bull_confidence += argument.confidence
            elif argument.stance == "BEAR":
                bear_confidence += argument.confidence

        # 3. 风险评估
        risk_level = risk_assessment.get("risk_level", "LOW")
        recommended_action = risk_assessment.get("recommended_action", "APPROVE")

        # 4. 做出决策
        # 如果风险过高，拒绝交易
        if recommended_action == "REJECT":
            return TradingDecision(
                ts_code=ts_code,
                action="HOLD",
                confidence=100.0,
                reasoning=f"风险过高（{risk_level}），拒绝交易。风险点：{', '.join(risk_assessment.get('risks', []))}",
                risk_assessment=risk_level,
                timestamp=datetime.now(),
            )

        # 根据多空辩论结果决策
        if bull_confidence > bear_confidence and recommended_action != "REDUCE":
            action = "BUY"
            confidence = bull_confidence / (bull_confidence + bear_confidence) * 100

            # 计算目标价、止损价、止盈价（基于默认风控参数）
            stop_loss_ratio = self.stop_loss_ratio
            take_profit_ratio = self.take_profit_ratio

            # 从分析结果推断当前价格
            current_price = 0.0
            for r in analysis_results:
                for k, v in r.key_indicators.items():
                    if k in ("MA5", "MA10") and isinstance(v, int | float) and v > 0:
                        current_price = v
                        break
                if current_price > 0:
                    break

            if current_price > 0:
                stop_loss_price = round(current_price * (1 - stop_loss_ratio), 2)
                take_profit_price = round(current_price * (1 + take_profit_ratio), 2)
            else:
                stop_loss_price = 0
                take_profit_price = 0

            return TradingDecision(
                ts_code=ts_code,
                action=action,
                quantity=None,
                target_price=take_profit_price,
                stop_loss=stop_loss_price,
                take_profit=take_profit_price,
                confidence=confidence,
                reasoning=f"多头置信度{bull_confidence:.1f}，空头置信度{bear_confidence:.1f}，看多理由更强",
                risk_assessment=risk_level,
                timestamp=datetime.now(),
            )
        if bear_confidence > bull_confidence:
            # 卖出
            action = "SELL"
            confidence = bear_confidence / (bull_confidence + bear_confidence) * 100

            return TradingDecision(
                ts_code=ts_code,
                action=action,
                quantity=None,  # 需要根据持仓计算
                confidence=confidence,
                reasoning=f"空头置信度{bear_confidence:.1f}，多头置信度{bull_confidence:.1f}，看空理由更强",
                risk_assessment=risk_level,
                timestamp=datetime.now(),
            )
        # 持有
        return TradingDecision(
            ts_code=ts_code,
            action="HOLD",
            confidence=50.0,
            reasoning="多空力量均衡，暂不明确方向，建议持有观望",
            risk_assessment=risk_level,
            timestamp=datetime.now(),
        )
