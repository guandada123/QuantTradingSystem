"""
高级风控规则 — 数据模型与常量

从 advanced_risk_rules.py 拆分；公开名称由 services.advanced_risk_rules 重新导出。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class RuleSeverity(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class RuleAction(Enum):
    ALERT_ONLY = "alert_only"  # 仅推送提醒
    RECOMMEND_SELL = "recommend_sell"  # 建议减仓
    RECOMMEND_FREEZE = "recommend_freeze"  # 建议冻结买入
    RECOMMEND_REDUCE = "recommend_reduce"  # 建议减仓N%
    SUGGEST_POSITION = "suggest_position"  # 建议仓位大小
    SUGGEST_ENTRY = "suggest_entry"  # 建议入场价位
    MARK_FLAGGED = "mark_flagged"  # 标记为红色警告


# R3 子判据「卖出后 N 日内创新高 → 延长冷却」的**显式 deferred 标记**。
# 为什么不用 None：`None` 同时表示「检查完成、无异常」与「根本没检查」，
# 两者混淆正是本项目头号故障模式（「看起来已实现、实则空转」，
# 见 2026-10-10 发现回路 disc-20261010-03）。缺数据源时必须返回一个
# **不可能被读成"通过"的值**。
NEW_HIGH_RULE_DEFERRED = "DEFERRED: 缺「卖出后区间行情」，sell_cooldown_new_high_days 未生效"


@dataclass
class RuleCheckResult:
    rule_id: str
    rule_name: str
    severity: RuleSeverity
    action: RuleAction
    triggered: bool
    symbol: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class PortfolioHolding:
    """简化持仓结构"""

    code: str
    name: str
    shares: int
    avg_cost: float
    current_price: float
    buy_date: str
    buy_prices: list[float] = field(default_factory=list)  # 多次买入价列表
