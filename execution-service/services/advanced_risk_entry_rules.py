"""
高级风控规则 — 入场 / 冷却类规则（R2 / R3 / R8 / R9）

从 advanced_risk_rules.py 拆分，以 Mixin 形式组合进 AdvancedRiskChecker，
保持实例方法（含私有 _check_* 方法）的调用方式不变。
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from .advanced_risk_models import (
    NEW_HIGH_RULE_DEFERRED,
    PortfolioHolding,
    RuleAction,
    RuleCheckResult,
    RuleSeverity,
)
from .advanced_risk_state import RuleStateManager

logger = logging.getLogger(__name__)


class EntryRulesMixin:
    """R2 暴跌冻结 / R3 卖飞冷却 / R8 入场区间 / R9 盈亏比（依赖 config/state/auto_execute）"""

    config: Any
    state: RuleStateManager
    auto_execute: bool

    # ——— R2: 暴跌日冻结买入 ———
    def _check_freeze_buy(
        self,
        symbol: str,
        current_price: float,
        market_data: dict[str, Any] | None = None,
    ) -> RuleCheckResult | None:
        """检查是否触发暴跌日买入冻结"""

        # 先检查是否已被冻结
        if self.state.is_frozen(symbol):
            freeze_info = self.state.state["freeze_list"][symbol]
            return RuleCheckResult(
                rule_id="R2_FREEZE_BUY",
                rule_name="暴跌日买入冻结",
                severity=RuleSeverity.WARNING,
                action=RuleAction.RECOMMEND_FREEZE,
                triggered=True,
                symbol=symbol,
                message=f"🚫 {symbol} 处于买入冻结期 ({freeze_info['frozen_at']})，原因: {freeze_info['reason']}"
                f"（自动解冻未实现，需人工解冻）",
                details={"frozen_since": freeze_info["frozen_at"], "reason": freeze_info["reason"]},
            )

        if not market_data:
            logger.info("R2: %s 无 market_data，跳过暴跌日买入冻结检查", symbol)
            return None

        # 检查暴跌条件
        # ⚠️ 符号约定：stock_drop_pct / sector_drop_pct 是「带符号涨跌幅」
        # （market_data_provider 灌入腾讯 change_percent/100，下跌为负、上涨为正）。
        # 故必须按负向比较，**不能**用 abs()——否则个股「上涨 ≥7%」会被误判为暴跌并冻结买入。
        stock_drop = market_data.get("stock_drop_pct", 0)
        sector_drop = market_data.get("sector_drop_pct", 0)
        limit_ratio = market_data.get("limit_down_up_ratio", 0)

        conditions_met = []
        if stock_drop <= -self.config.freeze_buy_stock_drop:
            conditions_met.append(
                f"个股跌幅 {abs(stock_drop):.1%} ≥ {self.config.freeze_buy_stock_drop:.0%}"
            )
        if sector_drop <= -self.config.freeze_buy_sector_drop:
            conditions_met.append(
                f"行业跌幅 {abs(sector_drop):.1%} ≥ {self.config.freeze_buy_sector_drop:.0%}"
            )
        if limit_ratio >= self.config.freeze_buy_limit_ratio:
            conditions_met.append(
                f"跌停/涨停比 {limit_ratio:.1f} ≥ {self.config.freeze_buy_limit_ratio}"
            )

        if not conditions_met:
            return None

        self.state.freeze_buy(symbol, f"暴跌日: {'; '.join(conditions_met)}")

        return RuleCheckResult(
            rule_id="R2_FREEZE_BUY",
            rule_name="暴跌日买入冻结",
            severity=RuleSeverity.CRITICAL,
            action=RuleAction.RECOMMEND_FREEZE,
            triggered=True,
            symbol=symbol,
            message=(
                f"🚫 暴跌触发买入冻结: {'; '.join(conditions_met)}。"
                f"⚠️ 冻结不会自动解除：「两连阳站上MA5 / 放量反包站上MA10」尚未实现（无行情数据源），"
                f"需人工解冻 —— python -m services.advanced_risk_rules --unfreeze {symbol}"
            ),
            details={
                "stock_drop_pct": stock_drop,
                "sector_drop_pct": sector_drop,
                "limit_ratio": limit_ratio,
                "frozen_at": datetime.now().isoformat(),
            },
        )

    # ——— R3: 卖飞冷却 ———
    def _check_sell_cooldown(self, symbol: str) -> RuleCheckResult | None:
        """检查卖出冷却期是否未过"""

        last_sell = self.state.get_last_sell(symbol)
        if not last_sell:
            return None

        sell_date = datetime.strptime(last_sell["date"], "%Y-%m-%d").date()
        days_since_sell = (date.today() - sell_date).days

        # 默认冷却 10 个交易日（当前实现按自然日近似，见 sell_cooldown_days 注释）
        cooldown = self.config.sell_cooldown_days

        # ⚠️ 「卖出后 N 日内创新高 → 延长冷却」**未实现**：_check_new_high_after_sell 返回
        # DEFERRED 标记（**不是 None**，见该函数 docstring），调用方不得读成"检查通过"。
        # 当前实际生效的延长判据是「该标的历史卖出次数 > 1」，与
        # sell_cooldown_new_high_days 的语义无关 —— 此处显式记录以免被误读为已生效。
        self._check_new_high_after_sell(symbol, last_sell)
        if (
            self.state.state["sell_history"].get(symbol)
            and len(self.state.state["sell_history"][symbol]) > 1
        ):
            logger.info(
                "R3: %s 历史卖出次数>1，按「多次卖出」延长冷却至 %d 天"
                "（创新高判据未实现，sell_cooldown_new_high_days=%d 未生效）",
                symbol,
                self.config.sell_cooldown_extended_days,
                self.config.sell_cooldown_new_high_days,
            )
            cooldown = self.config.sell_cooldown_extended_days

        if days_since_sell < cooldown:
            return RuleCheckResult(
                rule_id="R3_SELL_COOLDOWN",
                rule_name="卖飞冷却期",
                severity=RuleSeverity.WARNING,
                action=RuleAction.RECOMMEND_FREEZE,
                triggered=True,
                symbol=symbol,
                message=f"⏳ {symbol} 卖出仅 {days_since_sell} 天，冷却期 {cooldown} 天未过，禁止再次买入",
                details={
                    "last_sell_date": last_sell["date"],
                    "last_sell_price": last_sell["price"],
                    "days_since_sell": days_since_sell,
                    "cooldown_days": cooldown,
                },
            )

        return None

    def _check_new_high_after_sell(self, symbol: str, last_sell: dict) -> str:
        """R3 子判据「卖出后 N 日内创新高 → 延长冷却」—— ⛔ 当前 **DEFERRED**。

        判定需要「卖出日之后」的区间行情（逐日最高价）；现有数据源只提供实时快照，
        拿不到该区间序列。因此本函数**恒返回 `NEW_HIGH_RULE_DEFERRED`**：

          · 调用方必须把它读成「该判据**未激活**」；
          · **不可**读成「已检查、无异常」—— 这正是返回非 None 的原因。
          · 行情源接入后改为真实判定，返回 `""`（空串 = 已检查且未创新高）。

        Args:
            symbol: 标的
            last_sell: state 中的最近一次卖出记录（`date` / `price`）
        """
        logger.info(
            "R3: %s 创新高延长冷却判据 DEFERRED（缺「卖出后区间行情」；"
            "sell_cooldown_new_high_days=%d 未生效）。last_sell=%s@%s",
            symbol,
            self.config.sell_cooldown_new_high_days,
            last_sell.get("price"),
            last_sell.get("date"),
        )
        return NEW_HIGH_RULE_DEFERRED

    # ——— R8: 入场区间建议器 ———
    def _suggest_entry_range(
        self,
        symbol: str,
        current_price: float,
        market_data: dict[str, Any] | None = None,
    ) -> RuleCheckResult | None:
        """基于MA20偏离和20日价格分位数，给出分批买入建议"""
        if not market_data:
            logger.info("R8: %s 无 market_data，跳过入场区间建议", symbol)
            return None

        ma20 = market_data.get("ma20")
        high_20 = market_data.get("high_20d")
        low_20 = market_data.get("low_20d")
        rsi = market_data.get("rsi")

        if not ma20 or not high_20 or not low_20:
            logger.info("R8: %s market_data 缺 ma20/high_20d/low_20d，跳过入场区间建议", symbol)
            return None

        range_span = high_20 - low_20
        if range_span <= 0:
            return None

        percentile = (current_price - low_20) / range_span
        ma_deviation = (current_price - ma20) / ma20

        # 高位：不建议入场
        if rsi and rsi > 70:
            return RuleCheckResult(
                rule_id="R8_ENTRY_RANGE",
                rule_name="入场区间(过热)",
                severity=RuleSeverity.WARNING,
                action=RuleAction.SUGGEST_ENTRY,
                triggered=True,
                symbol=symbol,
                message=f"🔥 {symbol} RSI={rsi:.0f} >70 过热，暂缓买入。建议等待回调至MA20(¥{ma20:.2f})附近",
                details={"rsi": rsi, "ma20": ma20, "current_price": current_price},
            )

        # 中间区域：分批建议
        buy_zone_1 = round(ma20 * 0.97, 2)  # -3%
        buy_zone_2 = round(ma20 * 0.94, 2)  # -6%

        if percentile > 0.7:
            severity = RuleSeverity.INFO
            message = (
                f"📊 {symbol} 处于20日高位(分位{percentile:.0%})，"
                f"建议入场区: ¥{buy_zone_1}/¥{buy_zone_2}（MA20的-3%/-6%），"
                f"当前¥{current_price:.2f}，距MA20(¥{ma20:.2f})偏离{ma_deviation:.1%}"
            )
        elif percentile < 0.3:
            message = (
                f"📊 {symbol} 处于20日低位(分位{percentile:.0%})，"
                f"可考虑分批入场: ¥{current_price:.2f}"
            )
            severity = RuleSeverity.INFO
        else:
            return None

        return RuleCheckResult(
            rule_id="R8_ENTRY_RANGE",
            rule_name="入场区间建议",
            severity=severity,
            action=RuleAction.SUGGEST_ENTRY,
            triggered=True,
            symbol=symbol,
            message=message,
            details={
                "current_price": current_price,
                "ma20": ma20,
                "percentile": round(percentile * 100),
                "ma_deviation_pct": round(ma_deviation * 100, 2),
                "buy_zone_1": buy_zone_1,
                "buy_zone_2": buy_zone_2,
                "rsi": rsi,
            },
        )

    # ——— R9: 盈亏比预演 ———
    def _check_risk_reward(
        self,
        symbol: str,
        current_price: float,
        holding: PortfolioHolding | None = None,
        market_data: dict[str, Any] | None = None,
        target_price: float | None = None,
        stop_price: float | None = None,
    ) -> RuleCheckResult | None:
        """下单前校验盈亏比，低于 min_risk_reward_ratio（默认 1.8:1）标红"""
        if not target_price or not stop_price:
            logger.info(
                "R9: %s 未提供 target_price/stop_price，跳过盈亏比预演"
                "（该规则需人工给目标价与止损价，当前链路无此数据源）",
                symbol,
            )
            return None

        min_rr = self.config.min_risk_reward_ratio
        reward = target_price - current_price
        risk = current_price - stop_price
        if risk <= 0:
            return RuleCheckResult(
                rule_id="R9_RISK_REWARD",
                rule_name="盈亏比(无效)",
                severity=RuleSeverity.CRITICAL,
                action=RuleAction.MARK_FLAGGED,
                triggered=True,
                symbol=symbol,
                message=f"❌ {symbol} 止损价{stop_price:.2f}≥入场价{current_price:.2f}，盈亏比无效",
                details={"target_price": target_price, "stop_price": stop_price},
            )

        rr_ratio = reward / risk
        if rr_ratio < min_rr:
            return RuleCheckResult(
                rule_id="R9_RISK_REWARD",
                rule_name="盈亏比不足",
                severity=RuleSeverity.WARNING if rr_ratio >= 1.2 else RuleSeverity.CRITICAL,
                action=RuleAction.MARK_FLAGGED,
                triggered=True,
                symbol=symbol,
                message=(
                    f"🔴 {symbol} 盈亏比 {rr_ratio:.2f}:1 < {min_rr}:1，风险收益不佳。"
                    f"目标{target_price:.2f}/止损{stop_price:.2f}"
                ),
                details={
                    "rr_ratio": round(rr_ratio, 2),
                    "reward": round(reward, 2),
                    "risk": round(risk, 2),
                    "target_price": target_price,
                    "stop_price": stop_price,
                },
            )

        return RuleCheckResult(
            rule_id="R9_RISK_REWARD",
            rule_name="盈亏比达标",
            severity=RuleSeverity.INFO,
            action=RuleAction.ALERT_ONLY,
            triggered=True,
            symbol=symbol,
            message=f"✅ {symbol} 盈亏比 {rr_ratio:.2f}:1 ≥ {min_rr}:1 达标",
            details={
                "rr_ratio": round(rr_ratio, 2),
                "target_price": target_price,
                "stop_price": stop_price,
            },
        )
