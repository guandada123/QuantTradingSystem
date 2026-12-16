"""AIModelScheduler 跨 mixin 成员契约。

各 mixin 只实现自己那部分逻辑，但运行期通过 ``self`` 互调同一对象的其它方法。
这里集中声明跨 mixin 调用到的成员签名，供类型检查（mypy）识别；运行期均由对应
mixin 或门面类 ``AIModelScheduler`` 覆盖，不会执行到 ``raise NotImplementedError``。
"""

from typing import Any

from .enums import TaskComplexity, TaskType


class _AIModelSchedulerContract:
    """跨 mixin 成员声明（仅用于类型检查，运行时由 AIModelScheduler 覆盖）"""

    # 由 _CatalogMixin / _SelectMixin.__init__ 赋值
    total_budget: float
    used_budget: float
    redis_client: Any
    call_history: list[dict[str, Any]]
    MODEL_COST_COEFFICIENT: dict[str, float]
    MODEL_CAPABILITY_SCORE: dict[str, int]
    MODEL_SPEED_SCORE: dict[str, int]
    TASK_MODEL_MAPPING: dict[TaskType, list[str]]

    @property
    def remaining_budget(self) -> float:
        raise NotImplementedError

    def _select_most_capable_model(self, task_type: TaskType, complexity: TaskComplexity) -> str:
        raise NotImplementedError

    def _select_balanced_model(self, task_type: TaskType, complexity: TaskComplexity) -> str:
        raise NotImplementedError

    def _select_cost_optimized_model(self, task_type: TaskType, complexity: TaskComplexity) -> str:
        raise NotImplementedError

    def _estimate_task_cost(self, task_type: TaskType, model_cost_coefficient: float) -> float:
        raise NotImplementedError

    def record_usage(
        self,
        model: str,
        task_type: TaskType,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        status: str = "success",
    ) -> float:
        raise NotImplementedError
