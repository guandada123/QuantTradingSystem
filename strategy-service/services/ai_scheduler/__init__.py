"""
AI模型智能调度器（门面）
根据任务复杂度、实时预算、SLA要求，自动选择最合适的AI模型
实现成本优化（相比全用最贵模型节省60%以上）

实现拆分至：
- enums.py：TaskComplexity / TaskType / SLARequirement / ModelCapability
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- catalog.py：_CatalogMixin（模型成本系数、能力/速度评分、任务映射）
- select.py：_SelectMixin（__init__ / select_model / _select_* / _estimate_task_cost）
- budget.py：_BudgetMixin（record_usage / remaining_budget / get_cost_summary / reset_budget）

各子模块 logger 显式命名为 ``services.ai_scheduler``，与拆分前同一 logger 实例。
外部导入路径 ``services.ai_scheduler.{AIModelScheduler, TaskComplexity, TaskType,
SLARequirement, ModelCapability, logger}`` 保持不变。
"""

import logging

from .budget import _BudgetMixin
from .catalog import _CatalogMixin
from .enums import ModelCapability, SLARequirement, TaskComplexity, TaskType
from .select import _SelectMixin

logger = logging.getLogger(__name__)

__all__ = [
    "AIModelScheduler",
    "ModelCapability",
    "SLARequirement",
    "TaskComplexity",
    "TaskType",
    "logger",
]


class AIModelScheduler(_CatalogMixin, _SelectMixin, _BudgetMixin):
    """
    AI模型智能调度器 v2.0
    根据任务类型、复杂度、预算、SLA要求，自动选择最合适的模型
    集成真实AI模型调用和成本监控
    """
