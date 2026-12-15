"""
高级风控规则引擎 — 试运行版（2026-07-15）
基于实盘操作回溯审计报告的优化规则。

模式：
  - 默认：只提醒不执行（ADVANCED_RULES_AUTO_EXECUTE=False）
  - 所有规则产出：RuleCheckResult + Feishu卡片推送
  - 状态持久化到 JSON 文件，支持跨重启

十一大规则：
  R1: 强制止损硬化（硬阈值 + ATR动态）
  R2: 暴跌日禁止抄底闸门
  R3: 卖飞-回马枪冷却
  R4: T+3强制决策矩阵
  R5: 双账户合并记账与入场价告警
  R6: 卖飞缓解保留仓策略
  R7: 单票仓位上限（≤15%）
  R8: 入场区间建议器
  R9: 盈亏比预演（<1.8:1标红）
 R10: 飞书日报审计自动化
 R11: 交易日志联动

模块结构（2026-12 拆分，公共导入路径保持不变）：
  - advanced_risk_models.py     数据模型、枚举、RuleCheckResult/PortfolioHolding
  - advanced_risk_state.py      RuleStateManager（JSON 状态持久化）
  - advanced_risk_holding_rules.py  R1/R4/R5/R6/R7 规则
  - advanced_risk_entry_rules.py    R2/R3/R8/R9 规则
  - advanced_risk_card.py       飞书卡片渲染
  - advanced_risk_holdings.py   组合/持仓数据解析

Usage:
    from services.advanced_risk_rules import AdvancedRiskChecker
    checker = AdvancedRiskChecker(config)
    results = checker.run_all_checks(symbol, price, portfolio_data)
"""

from __future__ import annotations

import logging
from typing import Any

from .advanced_risk_card import build_empty_card, build_feishu_card
from .advanced_risk_entry_rules import EntryRulesMixin
from .advanced_risk_holding_rules import HoldingRulesMixin
from .advanced_risk_holdings import (
    create_portfolio_holding_from_dict,
    extract_live_holdings,
    extract_total_asset,
)
from .advanced_risk_models import (
    NEW_HIGH_RULE_DEFERRED,
    PortfolioHolding,
    RuleAction,
    RuleCheckResult,
    RuleSeverity,
)
from .advanced_risk_state import RuleStateManager

logger = logging.getLogger(__name__)

__all__ = [
    "NEW_HIGH_RULE_DEFERRED",
    "AdvancedRiskChecker",
    "PortfolioHolding",
    "RuleAction",
    "RuleCheckResult",
    "RuleSeverity",
    "RuleStateManager",
    "create_portfolio_holding_from_dict",
    "extract_live_holdings",
    "extract_total_asset",
]


class AdvancedRiskChecker(EntryRulesMixin, HoldingRulesMixin):
    """高级风控规则检查器"""

    def __init__(self, risk_config, market_data_provider=None):
        """
        Args:
            risk_config: RiskConfig 实例
            market_data_provider: 可选，市场数据提供者（用于获取行情/ATR/涨跌停等）
        """
        self.config = risk_config
        self.market = market_data_provider
        self.state = RuleStateManager(risk_config.advanced_rules_state_path)
        self.auto_execute = risk_config.advanced_rules_auto_execute

    def run_all_checks(
        self,
        symbol: str,
        current_price: float,
        holding: PortfolioHolding | None = None,
        market_data: dict[str, Any] | None = None,
        position_value: float = 0,
        total_asset: float = 0,
    ) -> list[RuleCheckResult]:
        """
        对指定标的运行所有高级规则。

        Args:
            symbol: 股票代码 (如 sh600584)
            current_price: 当前价格
            holding: 持仓数据（若已持仓）
            market_data: 市场数据（含 ATR/行业指数/涨跌停数等）
            position_value: 该标的持仓市值；<=0 时按 holding.shares × current_price 推算
            total_asset: 组合总资产；**必须传入** R7(仓位上限) 才会判定，否则 R7 跳过

        Returns:
            List[RuleCheckResult] 按严重程度排序

        Note:
            R6(卖飞保留仓) 不在本方法内，需显式调用 `_check_sell_retention`。
        """
        results: list[RuleCheckResult] = []

        if not self.config.advanced_rules_enabled:
            return results

        # R7 需要的持仓市值：未显式给出时按 股数 × 现价 推算，避免上游漏传导致 R7 静默失效
        if position_value <= 0 and holding and holding.shares > 0:
            position_value = holding.shares * current_price

        # R1: 止损检查（仅对持仓生效）
        if holding and holding.shares > 0:
            result_r1 = self._check_stop_loss(symbol, current_price, holding, market_data)
            if result_r1:
                results.append(result_r1)

        # R2: 暴跌日冻结检查
        result_r2 = self._check_freeze_buy(symbol, current_price, market_data)
        if result_r2:
            results.append(result_r2)

        # R3: 卖飞冷却检查
        result_r3 = self._check_sell_cooldown(symbol)
        if result_r3:
            results.append(result_r3)

        # R4: T+3 决策检查（仅对持仓生效）
        if holding and holding.shares > 0:
            result_r4 = self._check_t3_decision(symbol, current_price, holding)
            if result_r4:
                results.append(result_r4)

        # R5: 双账户合并记账（需portfolio上下文）
        if holding and holding.shares > 0:
            result_r5 = self._check_dual_account(symbol, holding, market_data)
            if result_r5:
                results.append(result_r5)

        # R7: 单票仓位上限（需组合上下文：position_value + total_asset）
        result_r7 = self._check_position_limit(symbol, holding, position_value, total_asset)
        if result_r7:
            results.append(result_r7)

        # R8: 入场区间建议（仅未持仓时触发）
        if not holding or holding.shares == 0:
            result_r8 = self._suggest_entry_range(symbol, current_price, market_data)
            if result_r8:
                results.append(result_r8)

        # R9: 盈亏比预演（需目标价和止损价）
        result_r9 = self._check_risk_reward(symbol, current_price, holding, market_data)
        if result_r9:
            results.append(result_r9)

        # 按严重程度排序
        severity_order = {RuleSeverity.CRITICAL: 0, RuleSeverity.WARNING: 1, RuleSeverity.INFO: 2}
        results.sort(key=lambda r: severity_order.get(r.severity, 99))

        # 记录违规
        for r in results:
            if r.triggered and r.severity in (RuleSeverity.CRITICAL, RuleSeverity.WARNING):
                self.state.add_violation(r.rule_id, symbol, r.message)

        return results

    # ——— 辅助方法 ———
    def _get_atr(self, symbol: str, market_data: dict[str, Any] | None = None) -> float | None:
        """获取 ATR(14)"""
        if market_data and "atr" in market_data:
            atr = market_data["atr"]
            return None if atr is None else float(atr)
        return None

    def to_feishu_card(self, results: list[RuleCheckResult]) -> dict:
        """将检查结果转换为飞书交互式卡片"""
        return build_feishu_card(results, self.auto_execute)

    def _build_empty_card(self) -> dict:
        return build_empty_card()


# ──────────────────── 人工解冻入口 ────────────────────
# R2「暴跌日买入冻结」当前**没有自动解冻**：解冻条件（两连阳站上MA5 / 放量反包站上MA10）
# 在代码中未实现，且缺行情数据源。因此冻结一旦写入就不会自行解除。
# 本 CLI 是 RuleStateManager.unfreeze_buy 的唯一调用方，供人工处置：
#   python -m services.advanced_risk_rules --list-frozen
#   python -m services.advanced_risk_rules --unfreeze sh600584


def _build_state_manager() -> RuleStateManager:
    # 延迟导入：本模块被 `python -m` 直接执行时，shared 包可能尚未进入 sys.path
    from shared.risk_config import RiskConfig

    return RuleStateManager(RiskConfig().advanced_rules_state_path)


def _cli(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="advanced_risk_rules",
        description="高级风控规则状态维护（人工解冻 R2 买入冻结）",
    )
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--list-frozen", action="store_true", help="列出当前处于买入冻结期的标的")
    actions.add_argument("--unfreeze", metavar="SYMBOL", help="解除指定标的的买入冻结")
    args = parser.parse_args(argv)

    state = _build_state_manager()

    if args.list_frozen:
        frozen: dict = state.state.get("freeze_list", {})
        if not frozen:
            print("当前无冻结标的")
            return 0
        for symbol, info in frozen.items():
            print(f"{symbol}\t{info.get('frozen_at', '')}\t{info.get('reason', '')}")
        return 0

    if not state.is_frozen(args.unfreeze):
        print(f"{args.unfreeze} 未处于冻结状态，无需解冻")
        return 0
    state.unfreeze_buy(args.unfreeze)
    print(f"已解除 {args.unfreeze} 的买入冻结")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
