"""
高级风控规则 — 持仓类规则（R1 / R4 / R5 / R6 / R7）

从 advanced_risk_rules.py 拆分，以 Mixin 形式组合进 AdvancedRiskChecker，
保持实例方法（含私有 _check_* 方法）的调用方式不变。
"""

from __future__ import annotations

import logging
from typing import Any

from .advanced_risk_models import PortfolioHolding, RuleAction, RuleCheckResult, RuleSeverity
from .advanced_risk_state import RuleStateManager

logger = logging.getLogger(__name__)


class HoldingRulesMixin:
    """R1 止损硬化 / R4 T+3 决策 / R5 双账户 / R6 保留仓 / R7 仓位上限"""

    config: Any
    state: RuleStateManager
    auto_execute: bool

    def _get_atr(self, symbol: str, market_data: dict[str, Any] | None = None) -> float | None:
        """由 AdvancedRiskChecker 提供实现"""
        raise NotImplementedError

    # ——— R1: 止损硬化 ———
    def _check_stop_loss(
        self,
        symbol: str,
        current_price: float,
        holding: PortfolioHolding,
        market_data: dict[str, Any] | None = None,
    ) -> RuleCheckResult | None:
        """双阈值止损：硬阈值(8%) 或 ATR动态阈值"""

        # 零成本保护：avg_cost 缺失/为 0 时下面 hard_pct 会除零崩溃。
        # 组合 JSON 里字段名不匹配就会走到这条路径（create_portfolio_holding_from_dict 默认 0.0），
        # 因此与 RiskController.check_stop_loss 一致做显式保护，而不是让它抛异常。
        if holding.avg_cost <= 0:
            logger.warning(
                "R1: %s 持仓均价为 %s（字段缺失或为0），无法计算止损位，已跳过止损判定",
                symbol,
                holding.avg_cost,
            )
            return None

        # Hard stop
        hard_stop_price = holding.avg_cost * (1 - self.config.stop_loss_hard_pct)
        hard_triggered = current_price <= hard_stop_price
        hard_pct = (current_price - holding.avg_cost) / holding.avg_cost

        # ATR stop
        atr = self._get_atr(symbol, market_data)
        if atr is None:
            # 显式记录：无 ATR 时 R1 只按硬止损判定，避免「规则静默降级」被当成规则通过
            logger.info(
                "R1: %s 无 ATR 数据（market_data 缺 atr 字段），本次仅按硬止损 %.0f%% 判定",
                symbol,
                self.config.stop_loss_hard_pct * 100,
            )
        atr_triggered = False
        atr_stop_price = None
        if atr and atr > 0:
            atr_stop_price = holding.avg_cost - self.config.stop_loss_atr_mult * atr
            atr_triggered = current_price <= atr_stop_price

        triggered = hard_triggered or atr_triggered

        if not triggered:
            return None

        # 确定触发原因
        reasons = []
        if hard_triggered:
            reasons.append(
                f"硬止损: {current_price:.2f} ≤ {hard_stop_price:.2f} (成本 {holding.avg_cost:.2f} × {1 - self.config.stop_loss_hard_pct:.0%})"
            )
        if atr_triggered and atr_stop_price:
            reasons.append(
                f"ATR止损: {current_price:.2f} ≤ {atr_stop_price:.2f} (ATR={atr:.2f} × {self.config.stop_loss_atr_mult})"
            )

        severity = RuleSeverity.CRITICAL if hard_triggered else RuleSeverity.WARNING
        action = RuleAction.RECOMMEND_SELL if self.auto_execute else RuleAction.ALERT_ONLY

        return RuleCheckResult(
            rule_id="R1_STOP_LOSS",
            rule_name="止损硬化",
            severity=severity,
            action=action,
            triggered=True,
            symbol=symbol,
            message=f"⚠️ {holding.name}({symbol}) 触发止损: {'; '.join(reasons)}",
            details={
                "current_price": current_price,
                "avg_cost": holding.avg_cost,
                "floating_pnl_pct": round(hard_pct * 100, 2),
                "hard_stop_price": round(hard_stop_price, 2),
                "atr_stop_price": round(atr_stop_price, 2) if atr_stop_price else None,
                "atr": round(atr, 2) if atr else None,
                "shares": holding.shares,
                "auto_execute": self.auto_execute,
            },
        )

    # ——— R4: T+3 决策矩阵 ———
    def _check_t3_decision(
        self,
        symbol: str,
        current_price: float,
        holding: PortfolioHolding,
    ) -> RuleCheckResult | None:
        """T+3 持仓满3天自动评估"""

        days_held = self.state.get_position_days(symbol)
        if days_held < 3:
            return None

        pnl_pct = (current_price - holding.avg_cost) / holding.avg_cost

        if pnl_pct >= self.config.t3_lock_profit_pct:
            severity = RuleSeverity.INFO
            action_pct = 0.30
            message = (
                f"💰 {holding.name}({symbol}) 持仓第 {days_held} 天，浮盈 {pnl_pct:.1%} ≥ "
                f"{self.config.t3_lock_profit_pct:.0%}，建议锁利卖出 30%（余仓追踪止盈=昨日低点/5EMA）"
            )
        elif pnl_pct <= -self.config.t3_reduce_light_pct:
            severity = RuleSeverity.CRITICAL
            action_pct = 0.50
            message = (
                f"🔴 {holding.name}({symbol}) 持仓第 {days_held} 天，浮亏 {pnl_pct:.1%} ≤ "
                f"-{self.config.t3_reduce_light_pct:.0%}，建议紧急减仓 50%"
            )
        elif pnl_pct <= -self.config.t3_reduce_early_pct:
            severity = RuleSeverity.WARNING
            action_pct = 0.30
            message = (
                f"🟡 {holding.name}({symbol}) 持仓第 {days_held} 天，浮亏 {pnl_pct:.1%}，"
                f"建议减仓 30%"
            )
        else:
            return None

        action = RuleAction.RECOMMEND_REDUCE if self.auto_execute else RuleAction.ALERT_ONLY

        return RuleCheckResult(
            rule_id="R4_T3_DECISION",
            rule_name="T+3 决策矩阵",
            severity=severity,
            action=action,
            triggered=True,
            symbol=symbol,
            message=message,
            details={
                "days_held": days_held,
                "pnl_pct": round(pnl_pct * 100, 2),
                "avg_cost": holding.avg_cost,
                "current_price": current_price,
                "recommend_sell_pct": round(action_pct * 100),
                "auto_execute": self.auto_execute,
            },
        )

    # ——— R5: 双账户合并记账 ———
    def _check_dual_account(
        self,
        symbol: str,
        holding: PortfolioHolding,
        market_data: dict[str, Any] | None = None,
    ) -> RuleCheckResult | None:
        """同一标的多次买入的加权成本与持有天数告警"""
        if not holding.buy_prices or len(holding.buy_prices) <= 1:
            return None

        # 检查是否有"高位接刀"：最新买入价显著高于最早买入价
        first_price = holding.buy_prices[0]
        last_price = holding.buy_prices[-1]
        premium_pct = (last_price - first_price) / first_price if first_price > 0 else 0

        if premium_pct > self.config.dual_account_premium_threshold:  # 默认 10%
            return RuleCheckResult(
                rule_id="R5_DUAL_ACCOUNT",
                rule_name="高位接刀告警",
                severity=RuleSeverity.WARNING,
                action=RuleAction.MARK_FLAGGED,
                triggered=True,
                symbol=symbol,
                message=f"🔺 {holding.name}({symbol}) 多次买入价差 {premium_pct:.1%}（首买{first_price:.2f}→末买{last_price:.2f}），疑似高位接刀",
                details={
                    "first_buy_price": first_price,
                    "last_buy_price": last_price,
                    "premium_pct": round(premium_pct * 100, 2),
                    "buy_count": len(holding.buy_prices),
                    "avg_cost": holding.avg_cost,
                },
            )
        return None

    # ——— R6: 卖飞保留仓 ———
    def _check_sell_retention(
        self,
        symbol: str,
        holding: PortfolioHolding,
        position_value: float,
        total_asset: float,
    ) -> RuleCheckResult | None:
        """清仓时建议保留跟踪仓。

        保留股数必须是整手（100 股整数倍且 ≥100 股）——A 股无法拆手交易。
        按比例算出的保留量不足 1 手时不给保留建议，避免产出「保留 1 股」这类不可下单的数字。

        ⚠️ 文案中的「2×ATR」指按**成本价锚定**的 ATR 固定止损，**不是移动止盈**。
        真正的移动止盈需要记录持仓期最高价（当前无该状态字段），属策略变更，须先回测。
        """
        if not holding or holding.shares <= 0:
            return None
        if position_value <= 0 or total_asset <= 0:
            logger.info("R6: %s 缺 position_value/total_asset，跳过保留仓建议", symbol)
            return None

        retention_pct = self.config.sell_retention_pct
        # 整手向下取整（铁律：A 股股数必须为 100 的整数倍且 ≥100）
        retention_shares = int(holding.shares * retention_pct / 100) * 100
        if retention_shares < 100:
            logger.info(
                "R6: %s 持仓 %d 股，按 %.0f%% 算出的保留量不足 1 手，不给保留建议",
                symbol,
                holding.shares,
                retention_pct * 100,
            )
            return None

        return RuleCheckResult(
            rule_id="R6_SELL_RETENTION",
            rule_name="卖飞保留仓",
            severity=RuleSeverity.INFO,
            action=RuleAction.SUGGEST_POSITION,
            triggered=True,
            symbol=symbol,
            message=(
                f"📌 若清仓{holding.name}，建议保留 {retention_shares} 股({retention_pct:.0%})作跟踪仓，"
                f"按成本价锚定的 {self.config.stop_loss_atr_mult}×ATR 固定止损管理"
            ),
            details={
                "total_shares": holding.shares,
                "suggested_retention": retention_shares,
                "retention_pct": retention_pct,
                "position_value": position_value,
            },
        )

    # ——— R7: 单票仓位上限 ———
    def _check_position_limit(
        self,
        symbol: str,
        holding: PortfolioHolding | None = None,
        position_value: float = 0,
        total_asset: float = 0,
    ) -> RuleCheckResult | None:
        """单票仓位不得超过 max_single_position_ratio（默认 15%）"""
        if not holding or holding.shares <= 0:
            return None
        if total_asset <= 0:
            logger.info("R7: %s 未传 total_asset（缺组合上下文），跳过仓位上限检查", symbol)
            return None

        ratio = position_value / total_asset
        limit = self.config.max_single_position_ratio

        if ratio > limit:
            return RuleCheckResult(
                rule_id="R7_POSITION_LIMIT",
                rule_name="仓位上限告警",
                severity=RuleSeverity.WARNING,
                action=RuleAction.RECOMMEND_REDUCE,
                triggered=True,
                symbol=symbol,
                message=f"⚠️ {holding.name}({symbol}) 仓位 {ratio:.1%} 超过{limit:.0%}上限，建议减仓至{limit:.0%}以内",
                details={
                    "current_ratio": round(ratio * 100, 2),
                    "limit_ratio": round(limit * 100),
                    "position_value": position_value,
                    "total_asset": total_asset,
                },
            )
        # 近上限提醒
        if ratio > limit * 0.8:
            return RuleCheckResult(
                rule_id="R7_POSITION_LIMIT",
                rule_name="仓位近上限提醒",
                severity=RuleSeverity.INFO,
                action=RuleAction.ALERT_ONLY,
                triggered=True,
                symbol=symbol,
                message=f"ℹ️ {holding.name}({symbol}) 仓位 {ratio:.1%} 接近{limit:.0%}上限",
                details={"current_ratio": round(ratio * 100, 2), "limit_ratio": round(limit * 100)},
            )
        return None
