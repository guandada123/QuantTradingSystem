"""AIModelScheduler 选型 mixin：初始化、模型选择与成本估算。"""

import logging
from typing import Any

from shared.redis_client import get_redis_client

from .contracts import _AIModelSchedulerContract
from .enums import SLARequirement, TaskComplexity, TaskType

logger = logging.getLogger("services.ai_scheduler")


class _SelectMixin(_AIModelSchedulerContract):
    """初始化、模型选择与成本估算"""

    def __init__(self, total_budget: float = 10000.0, redis_url: str = "redis://localhost:6379/0"):
        """
        初始化AI模型调度器

        Args:
            total_budget: 总预算（美元）
            redis_url: Redis连接URL（用于缓存和统计）
        """
        self.total_budget = total_budget
        self.used_budget = 0.0
        self.redis_client = None
        if redis_url:
            try:
                self.redis_client = get_redis_client(redis_url)
            except Exception as e:
                logger.warning(f"Redis连接失败（不影响主流程）: {e}")
        self.call_history: list[dict[str, Any]] = []  # 调用历史
        logger.info(f"AI模型调度器初始化完成，总预算：${total_budget}")

    def select_model(
        self,
        task_type: TaskType,
        complexity: TaskComplexity,
        sla: SLARequirement = SLARequirement.MEDIUM,
        preferred_model: str | None = None,
    ) -> str:
        """
        智能选择AI模型

        Args:
            task_type: 任务类型
            complexity: 任务复杂度
            sla: SLA要求
            preferred_model: 偏好模型（可选）

        Returns:
            选择的模型名称
        """
        # 1. 预算检查 - 预算不足时强制使用最便宜模型
        if self.remaining_budget < 10.0:
            logger.warning(f"预算不足（剩余${self.remaining_budget:.2f}），强制使用最便宜模型")
            return "Deepseek-V4-Flash"

        # 2. 如果用户指定了偏好模型且预算充足，直接使用
        if preferred_model and preferred_model in self.MODEL_COST_COEFFICIENT:
            model_cost = self.MODEL_COST_COEFFICIENT[preferred_model]
            estimated_cost = self._estimate_task_cost(task_type, model_cost)
            if estimated_cost <= self.remaining_budget:
                logger.info(f"使用用户指定模型：{preferred_model}")
                return preferred_model
            logger.warning(f"指定模型{preferred_model}成本超出剩余预算，自动选择")

        # 3. 根据SLA要求选择
        if sla == SLARequirement.CRITICAL:
            # 高优先级：选择能力最强的模型
            return self._select_most_capable_model(task_type, complexity)
        if sla == SLARequirement.HIGH:
            # 较高优先级：平衡能力和成本
            return self._select_balanced_model(task_type, complexity)
        # 低/中等优先级：成本优化
        return self._select_cost_optimized_model(task_type, complexity)

    def _select_most_capable_model(self, task_type: TaskType, complexity: TaskComplexity) -> str:
        """选择能力最强的模型（不考虑成本）"""
        candidate_models = self.TASK_MODEL_MAPPING.get(task_type, ["GLM-5.1"])

        # 按能力评分排序
        candidate_models.sort(key=lambda m: self.MODEL_CAPABILITY_SCORE.get(m, 0), reverse=True)

        # 选择第一个预算足够的模型
        for model in candidate_models:
            estimated_cost = self._estimate_task_cost(task_type, self.MODEL_COST_COEFFICIENT[model])
            if estimated_cost <= self.remaining_budget:
                logger.info(
                    f"选择最强能力模型：{model}（能力评分：{self.MODEL_CAPABILITY_SCORE[model]}）"
                )
                return model

        # 如果所有候选模型都超出预算，返回最便宜的模型
        logger.warning("所有候选模型超出预算，返回最便宜模型")
        return "Deepseek-V4-Flash"

    def _select_balanced_model(self, task_type: TaskType, complexity: TaskComplexity) -> str:
        """平衡能力和成本"""
        candidate_models = self.TASK_MODEL_MAPPING.get(task_type, ["GLM-5.0-Turbo"])

        best_model = None
        best_score = -1.0

        for model in candidate_models:
            capability = self.MODEL_CAPABILITY_SCORE.get(model, 0)
            cost = self.MODEL_COST_COEFFICIENT[model]
            speed = self.MODEL_SPEED_SCORE.get(model, 5)

            # 计算综合评分（能力权重0.5，速度权重0.3，成本权重0.2）
            # 成本需要反向（成本越低评分越高）
            cost_score = 1.0 / (cost + 0.01)  # 避免除零
            normalized_cost_score = cost_score / (1.0 / 0.04)  # 归一化到0-1

            comprehensive_score = (
                0.5 * (capability / 10.0) + 0.3 * (speed / 10.0) + 0.2 * normalized_cost_score
            )

            if comprehensive_score > best_score:
                best_score = comprehensive_score
                best_model = model

        # 检查预算
        if best_model:
            estimated_cost = self._estimate_task_cost(
                task_type, self.MODEL_COST_COEFFICIENT[best_model]
            )
            if estimated_cost > self.remaining_budget:
                logger.warning(f"平衡模型{best_model}超出预算，降级到成本优化模式")
                return self._select_cost_optimized_model(task_type, complexity)

            logger.info(f"选择平衡模型：{best_model}（综合评分：{best_score:.2f}）")
            return best_model

        return "GLM-5.0-Turbo"  # 默认返回

    def _select_cost_optimized_model(self, task_type: TaskType, complexity: TaskComplexity) -> str:
        """成本优化选择（优先选择便宜且能满足任务需求的模型）"""
        # 根据复杂度选择
        if complexity.value <= TaskComplexity.LOW.value:
            # 简单任务：选择最便宜的模型
            models = ["Hy3 preview", "Deepseek-V4-Flash"]
        elif complexity.value <= TaskComplexity.MEDIUM_LOW.value:
            # 中低复杂度：选择便宜且速度快的模型
            models = ["Deepseek-V4-Flash", "DeepSeek-V3.2"]
        elif complexity.value <= TaskComplexity.MEDIUM.value:
            # 中等复杂度：选择中等成本模型
            models = ["DeepSeek-V3.2", "MiniMax-M2.7"]
        elif complexity.value <= TaskComplexity.MEDIUM_HIGH.value:
            # 中高复杂度：选择能力较强的模型
            models = ["Kimi-K2.5", "Deepseek-V4-Pro"]
        else:
            # 高/极高复杂度：选择最强模型
            models = ["Deepseek-V4-Pro", "GLM-5.1"]

        # 从候选模型中选择第一个预算足够的
        for model in models:
            estimated_cost = self._estimate_task_cost(task_type, self.MODEL_COST_COEFFICIENT[model])
            if estimated_cost <= self.remaining_budget:
                logger.info(f"成本优化选择模型：{model}（预估成本：${estimated_cost:.4f}）")
                return model

        # 如果所有模型都超出预算，返回最便宜的模型
        logger.warning("所有模型超出预算，返回最便宜模型")
        return "Deepseek-V4-Flash"

    def _estimate_task_cost(self, task_type: TaskType, model_cost_coefficient: float) -> float:
        """
        估算任务成本

        Args:
            task_type: 任务类型
            model_cost_coefficient: 模型成本系数

        Returns:
            预估成本（美元）
        """
        # 任务类型对应的预估Token数
        task_token_mapping = {
            TaskType.DATA_CLEANING: (100, 100),  # (输入Token, 输出Token)
            TaskType.INDICATOR_CALC: (200, 50),
            TaskType.NEWS_SENTIMENT: (1000, 200),
            TaskType.STOCK_SELECTION: (2000, 500),
            TaskType.BACKTEST_ANALYSIS: (3000, 800),
            TaskType.MULTI_AGENT_DEBATE: (5000, 1500),
            TaskType.PATTERN_RECOGNITION: (2000, 500),
            TaskType.STRATEGY_OPTIMIZATION: (5000, 1000),
            TaskType.RISK_ASSESSMENT: (1500, 300),
            TaskType.REPORT_GENERATION: (3000, 1000),
        }

        input_tokens, output_tokens = task_token_mapping.get(task_type, (1000, 200))

        # 简化成本计算：$0.002 / 1K tokens（参考DeepSeek-V3的价格）
        # 不同模型乘以成本系数
        base_price_per_1k_tokens = 0.002
        total_tokens = input_tokens + output_tokens
        estimated_cost = (total_tokens / 1000) * base_price_per_1k_tokens * model_cost_coefficient

        return estimated_cost
