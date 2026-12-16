"""
多智能体协作框架 — 智能体实现（门面）

包含 8 个智能体子类，按职责拆分在同名子包的各子模块中：
- analysts.py：4 位分析师（FundamentalAnalyst / TechnicalAnalyst /
  MoneyFlowAnalyst / SentimentAnalyst）
- researchers.py：BullResearcher / BearResearcher
- risk.py：RiskManager
- trader.py：Trader（最终决策者）

外部导入路径 `services.multi_agent.agents` 保持不变。
v2.2 变更：提示词外置为 YAML 配置文件，支持非程序员调优
"""

import logging

from .analysts import (
    FundamentalAnalyst,
    MoneyFlowAnalyst,
    SentimentAnalyst,
    TechnicalAnalyst,
)
from .researchers import BearResearcher, BullResearcher
from .risk import RiskManager
from .trader import Trader

logger = logging.getLogger(__name__)

__all__ = [
    "FundamentalAnalyst",
    "TechnicalAnalyst",
    "MoneyFlowAnalyst",
    "SentimentAnalyst",
    "BullResearcher",
    "BearResearcher",
    "RiskManager",
    "Trader",
]
