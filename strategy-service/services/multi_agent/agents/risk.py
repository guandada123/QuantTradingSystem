"""多智能体协作框架 — 风险管理员智能体

从 agents.py 拆分而来：RiskManager。
导入路径仍为 services.multi_agent.agents。
"""

import logging
from typing import Any

from ..base import BaseAgent
from ..models import TradingDecision

logger = logging.getLogger("services.multi_agent.agents")


# ============================================
# 风险管理智能体
# ============================================


class RiskManager(BaseAgent):
    """风险管理员智能体"""

    def __init__(self, model_scheduler=None, ai_client=None):
        super().__init__("风险管理员", model_scheduler, ai_client)
        self.max_position_ratio = 0.30  # 单只股票最大仓位30%
        self.max_total_positions = 3  # 最大持仓数量
        self.stop_loss_ratio = 0.08  # 止损比例8%
        self.take_profit_ratio = 0.30  # 止盈比例30%
        self.min_daily_volume = 1_000_000  # 最小日均成交额（万），用于流动性检查

    def assess_risk(
        self,
        ts_code: str,
        current_position: dict[str, Any],
        trading_decision: TradingDecision,
        market_context: dict[str, Any],
    ) -> dict[str, Any]:
        """
        评估交易风险
        返回：风险评分、建议操作、风险提示
        """
        logger.info(f"{self.name}正在评估{ts_code}的交易风险")

        risks = []
        risk_score = 0  # 0-100，分数越高风险越大

        # 1. 仓位风险
        if current_position:
            position_ratio = current_position.get("market_value", 0) / market_context.get(
                "total_assets", 1
            )
            if position_ratio > self.max_position_ratio:
                risks.append(
                    f"仓位超标：当前{(position_ratio * 100):.1f}%，最大{self.max_position_ratio * 100}%"
                )
                risk_score += 30

        # 2. 持仓数量风险
        total_positions = market_context.get("total_positions", 0)
        if total_positions >= self.max_total_positions and trading_decision.action == "BUY":
            risks.append(f"持仓数量超标：当前{total_positions}只，最大{self.max_total_positions}只")
            risk_score += 25

        # 3. 止损风险
        if current_position and trading_decision.action == "HOLD":
            cost_price = current_position.get("cost_price", 0)
            current_price = current_position.get("current_price", 0)
            loss_ratio = (current_price - cost_price) / cost_price if cost_price > 0 else 0

            if loss_ratio < -self.stop_loss_ratio:
                risks.append(
                    f"触发止损：亏损{(abs(loss_ratio) * 100):.1f}%，止损线{self.stop_loss_ratio * 100}%"
                )
                risk_score += 40

        # 4. 市场整体风险
        market_trend = market_context.get("market_trend", "neutral")
        if market_trend == "bearish" and trading_decision.action == "BUY":
            risks.append("市场处于下降趋势，不建议买入")
            risk_score += 20

        # 5. 流动性风险 (使用 context 中的 volume/turnover)
        volume = market_context.get("volume", 0)
        turnover = market_context.get("turnover_ratio", 0)
        if volume > 0 and volume < self.min_daily_volume:
            risks.append(f"流动性不足：日均成交{volume:.0f}万 < {self.min_daily_volume}万")
            risk_score += 15
        # 将来可接入 Tushare daily_basic (vol/turnover_rate) 获取准确数据

        # 确定风险等级
        if risk_score >= 70:
            risk_level = "CRITICAL"
            recommended_action = "REJECT"  # 拒绝交易
        elif risk_score >= 40:
            risk_level = "HIGH"
            recommended_action = "REDUCE"  # 降低仓位
        elif risk_score >= 20:
            risk_level = "MEDIUM"
            recommended_action = "CAUTION"  # 谨慎操作
        else:
            risk_level = "LOW"
            recommended_action = "APPROVE"  # 批准交易

        return {
            "ts_code": ts_code,
            "risk_score": risk_score,
            "risk_level": risk_level,
            "risks": risks,
            "recommended_action": recommended_action,
            "max_position_ratio": self.max_position_ratio,
            "stop_loss_price": trading_decision.stop_loss,
            "take_profit_price": trading_decision.take_profit,
        }
