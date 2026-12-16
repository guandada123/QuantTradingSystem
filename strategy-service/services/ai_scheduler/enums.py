"""AI 模型调度枚举：任务复杂度 / 任务类型 / SLA / 模型能力。"""

from enum import Enum


class TaskComplexity(Enum):
    """任务复杂度枚举"""

    LOW = 1  # 简单任务：数据清洗、格式转换
    MEDIUM_LOW = 3  # 中低复杂度：技术指标计算
    MEDIUM = 5  # 中等复杂度：新闻摘要、情绪分析
    MEDIUM_HIGH = 7  # 中高复杂度：选股报告、策略回测
    HIGH = 8  # 高复杂度：多智能体辩论、复杂模式识别
    CRITICAL = 10  # 极高复杂度：策略优化、强化学习


class TaskType(Enum):
    """任务类型枚举"""

    DATA_CLEANING = "data_cleaning"  # 数据清洗
    INDICATOR_CALC = "indicator_calculation"  # 技术指标计算
    NEWS_SENTIMENT = "news_sentiment"  # 新闻情绪分析
    STOCK_SELECTION = "stock_selection"  # 选股报告生成
    BACKTEST_ANALYSIS = "backtest_analysis"  # 策略回测分析
    MULTI_AGENT_DEBATE = "multi_agent_debate"  # 多智能体辩论
    PATTERN_RECOGNITION = "pattern_recognition"  # 复杂模式识别
    STRATEGY_OPTIMIZATION = "strategy_optimization"  # 策略优化
    RISK_ASSESSMENT = "risk_assessment"  # 风险评估
    REPORT_GENERATION = "report_generation"  # 报告生成


class SLARequirement(Enum):
    """SLA要求枚举"""

    LOW = "low"  # 低优先级：可以等待
    MEDIUM = "medium"  # 中等优先级：正常处理
    HIGH = "high"  # 高优先级：快速响应
    CRITICAL = "critical"  # 极高优先级：立即响应


class ModelCapability(Enum):
    """模型能力枚举"""

    CHEAPEST = "cheapest"  # 最便宜
    FASTEST = "fastest"  # 最快
    BALANCED = "balanced"  # 平衡
    MOST_CAPABLE = "most_capable"  # 最强大
