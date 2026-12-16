"""AIModelScheduler 预算 mixin：用量记账、预算查询与成本摘要。"""

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from .contracts import _AIModelSchedulerContract
from .enums import TaskType

logger = logging.getLogger("services.ai_scheduler")


class _BudgetMixin(_AIModelSchedulerContract):
    """用量记账、预算查询与成本摘要"""

    def record_usage(
        self,
        model: str,
        task_type: TaskType,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        status: str = "success",
    ) -> float:
        """
        记录模型使用情况和成本

        Args:
            model: 使用的模型名称
            task_type: 任务类型
            input_tokens: 输入Token数
            output_tokens: 输出Token数
            latency_ms: 延迟（毫秒）
            status: 状态（success/failed/timeout）

        Returns:
            本次调用成本（美元）
        """
        # 计算成本
        cost_coefficient = self.MODEL_COST_COEFFICIENT.get(model, 1.0)
        base_price_per_1k_tokens = 0.002
        total_tokens = input_tokens + output_tokens
        cost = (total_tokens / 1000) * base_price_per_1k_tokens * cost_coefficient

        # 更新已用预算
        self.used_budget += cost

        # 记录调用历史
        call_record = {
            "timestamp": datetime.now().isoformat(),
            "model": model,
            "task_type": task_type.value,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "cost": cost,
            "latency_ms": latency_ms,
            "status": status,
        }
        self.call_history.append(call_record)

        # 写入Redis（用于统计和监控）- 仅当Redis可用
        if self.redis_client:
            try:
                redis_key = f"ai_call_log:{datetime.now().strftime('%Y%m%d')}"
                self.redis_client.lpush(redis_key, json.dumps(call_record))
                self.redis_client.expire(redis_key, 7 * 24 * 3600)
            except Exception as e:
                logger.warning(f"Redis写入失败（不影响主流程）: {e}")

        logger.info(
            f"AI调用记录：模型={model}, 任务={task_type.value}, "
            f"Token={total_tokens}, 成本=${cost:.4f}, "
            f"剩余预算=${self.remaining_budget:.2f}"
        )

        return cost

    @property
    def remaining_budget(self) -> float:
        """剩余预算"""
        return self.total_budget - self.used_budget

    def get_cost_summary(self, days: int = 7) -> dict[str, Any]:
        """
        获取成本统计摘要

        Args:
            days: 统计最近N天的调用记录

        Returns:
            成本统计摘要
        """
        # 从Redis读取最近N天的调用记录
        all_calls = []
        if self.redis_client:
            try:
                for i in range(days):
                    date = (datetime.now() - timedelta(days=i)).strftime("%Y%m%d")
                    redis_key = f"ai_call_log:{date}"
                    calls = self.redis_client.lrange(redis_key, 0, -1)
                    for call in calls:
                        all_calls.append(json.loads(call))
            except Exception as e:
                logger.warning(f"Redis读取失败（使用内存数据）: {e}")

        # 回退到内存记录
        if not all_calls:
            all_calls = list(self.call_history)

        if not all_calls:
            return {"total_cost": 0.0, "call_count": 0}

        # 统计
        total_cost = sum(c["cost"] for c in all_calls)
        call_count = len(all_calls)
        avg_cost_per_call = total_cost / call_count if call_count > 0 else 0

        # 按模型统计
        model_stats = {}
        for call in all_calls:
            model = call["model"]
            if model not in model_stats:
                model_stats[model] = {"call_count": 0, "total_cost": 0.0, "total_tokens": 0}
            model_stats[model]["call_count"] += 1
            model_stats[model]["total_cost"] += call["cost"]
            model_stats[model]["total_tokens"] += call["total_tokens"]

        return {
            "total_cost": total_cost,
            "call_count": call_count,
            "avg_cost_per_call": avg_cost_per_call,
            "remaining_budget": self.remaining_budget,
            "budget_usage_ratio": self.used_budget / max(self.total_budget, 0.01),
            "model_stats": model_stats,
            "days": days,
        }

    def reset_budget(self, new_budget: float):
        """重置预算"""
        self.total_budget = new_budget
        self.used_budget = 0.0
        self.call_history = []
        logger.info(f"预算已重置：新预算=${new_budget:.2f}")
