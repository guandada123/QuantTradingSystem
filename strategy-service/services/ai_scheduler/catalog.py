"""AIModelScheduler 模型目录 mixin：成本系数、能力/速度评分与任务映射。"""

from .contracts import _AIModelSchedulerContract
from .enums import TaskType


class _CatalogMixin(_AIModelSchedulerContract):
    """模型成本系数、能力/速度评分与任务映射"""

    # 模型成本系数
    MODEL_COST_COEFFICIENT = {
        "Hy3 preview": 0.04,  # 限时折扣，性价比最高
        "Deepseek-V4-Flash": 0.06,  # 极便宜，适合简单任务
        "Deepseek-V4-Pro": 0.16,  # 推理能力强，性价比高
        "DeepSeek-V3.2": 0.29,  # 中文理解能力强
        "MiniMax-M2.7": 0.26,  # 长文本生成优化
        "Kimi-K2.5": 0.45,  # 逻辑推理能力强
        "Kimi-K2.6": 0.59,  # 多轮对话能力强
        "GLM-5.0-Turbo": 0.95,  # 平衡性能与成本
        "GLM-5v-Turbo": 0.95,  # 支持图表理解
        "GLM-5.1": 1.06,  # 最强推理能力
        "Auto": 0.40,  # 自动选择（中等成本）
    }

    # 模型能力评分（1-10分）
    MODEL_CAPABILITY_SCORE = {
        "Hy3 preview": 6,  # 中等能力
        "Deepseek-V4-Flash": 5,  # 基础能力
        "Deepseek-V4-Pro": 8,  # 强推理能力
        "DeepSeek-V3.2": 7,  # 强中文理解
        "MiniMax-M2.7": 7,  # 强长文本生成
        "Kimi-K2.5": 8,  # 强逻辑推理
        "Kimi-K2.6": 8,  # 强多轮对话
        "GLM-5.0-Turbo": 8,  # 强平衡能力
        "GLM-5v-Turbo": 8,  # 强多模态理解
        "GLM-5.1": 10,  # 最强推理能力
        "Auto": 7,  # 中等能力
    }

    # 模型速度评分（1-10分，10=最快）
    MODEL_SPEED_SCORE = {
        "Hy3 preview": 9,  # 很快
        "Deepseek-V4-Flash": 10,  # 最快
        "Deepseek-V4-Pro": 7,  # 快
        "DeepSeek-V3.2": 7,  # 快
        "MiniMax-M2.7": 6,  # 中等
        "Kimi-K2.5": 6,  # 中等
        "Kimi-K2.6": 6,  # 中等
        "GLM-5.0-Turbo": 7,  # 快
        "GLM-5v-Turbo": 6,  # 中等
        "GLM-5.1": 5,  # 较慢（最强模型）
        "Auto": 8,  # 快
    }

    # 任务类型与推荐模型映射
    TASK_MODEL_MAPPING = {
        TaskType.DATA_CLEANING: ["Deepseek-V4-Flash", "Hy3 preview"],
        TaskType.INDICATOR_CALC: ["Hy3 preview", "Deepseek-V4-Flash"],
        TaskType.NEWS_SENTIMENT: ["DeepSeek-V3.2", "MiniMax-M2.7"],
        TaskType.STOCK_SELECTION: ["MiniMax-M2.7", "Kimi-K2.5"],
        TaskType.BACKTEST_ANALYSIS: ["Kimi-K2.5", "GLM-5.0-Turbo"],
        TaskType.MULTI_AGENT_DEBATE: ["Kimi-K2.6", "GLM-5.1"],
        TaskType.PATTERN_RECOGNITION: ["Deepseek-V4-Pro", "GLM-5.1"],
        TaskType.STRATEGY_OPTIMIZATION: ["GLM-5.1", "Deepseek-V4-Pro"],
        TaskType.RISK_ASSESSMENT: ["Kimi-K2.6", "Deepseek-V4-Pro"],
        TaskType.REPORT_GENERATION: ["MiniMax-M2.7", "GLM-5.0-Turbo"],
    }
