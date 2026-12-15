"""
高级风控规则 — JSON 状态持久化（冷却 / 冻结 / T+3 天数 / 违规记录）

从 advanced_risk_rules.py 拆分；由 services.advanced_risk_rules 重新导出 RuleStateManager。
"""

import json
import logging
import os
from datetime import date, datetime

logger = logging.getLogger(__name__)


class RuleStateManager:
    """持久化规则状态（冷却期 / T+3 标记 / 历史交易记录）"""

    def __init__(self, state_path: str):
        self.state_path = state_path
        self.state = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path, encoding="utf-8") as f:
                    loaded: dict = json.load(f)
                    return loaded
            except (OSError, json.JSONDecodeError):
                logger.warning(
                    f"Failed to load rule state from {self.state_path}, using empty state"
                )
        return self._default_state()

    def _default_state(self) -> dict:
        return {
            "freeze_list": {},  # {symbol: {"frozen_at": ISO, "thaw_condition": str}}
            "sell_history": {},  # {symbol: [{"date": str, "price": float}, ...]}
            "position_days": {},  # {symbol: {"first_buy": ISO, "days_held": int}}
            "rule_violations": [],  # 历史违规记录
            "last_updated": datetime.now().isoformat(),
        }

    def save(self):
        self.state["last_updated"] = datetime.now().isoformat()
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False, indent=2)

    def is_frozen(self, symbol: str) -> bool:
        return symbol in self.state["freeze_list"]

    def freeze_buy(self, symbol: str, reason: str):
        self.state["freeze_list"][symbol] = {
            "frozen_at": datetime.now().isoformat(),
            "reason": reason,
        }
        self.save()

    def unfreeze_buy(self, symbol: str):
        self.state["freeze_list"].pop(symbol, None)
        self.save()

    def record_sell(self, symbol: str, price: float):
        if symbol not in self.state["sell_history"]:
            self.state["sell_history"][symbol] = []
        self.state["sell_history"][symbol].append(
            {
                "date": date.today().isoformat(),
                "price": price,
            }
        )
        self.save()

    def get_last_sell(self, symbol: str) -> dict | None:
        history = self.state["sell_history"].get(symbol, [])
        return history[-1] if history else None

    def record_buy(self, symbol: str, price: float):
        """记录一次买入。

        ⚠️ days_held 的语义是「有买入记录的天数」，**不是**自然日或交易日持仓天数。
        因此同一天内多次买入（加仓 / 分批建仓）只计 1 天，否则 R4「T+3」会提前触发。
        若要改成真实持仓天数，应改为用 first_buy 日期与交易日历求差，属策略口径变更，
        须先回测，不在此处顺手改。
        """
        today = date.today().isoformat()
        entry = self.state["position_days"].get(symbol)
        if entry is None:
            self.state["position_days"][symbol] = {
                "first_buy": today,
                "last_buy": today,
                "days_held": 1,
            }
        elif entry.get("last_buy") != today:
            # 仅当今天还没有买入记录时才 +1（老状态文件无 last_buy 字段 → 迁移时首次递增）
            entry["days_held"] = int(entry.get("days_held", 0)) + 1
            entry["last_buy"] = today
        self.save()

    def get_position_days(self, symbol: str) -> int:
        return int(self.state["position_days"].get(symbol, {}).get("days_held", 0))

    def add_violation(self, rule_id: str, symbol: str, message: str):
        self.state["rule_violations"].append(
            {
                "rule_id": rule_id,
                "symbol": symbol,
                "message": message,
                "timestamp": datetime.now().isoformat(),
            }
        )
        # 只保留最近 100 条
        if len(self.state["rule_violations"]) > 100:
            self.state["rule_violations"] = self.state["rule_violations"][-100:]
        self.save()
