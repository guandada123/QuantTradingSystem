"""PerformanceCalculator 基础 mixin：__init__ 配置持有。"""

from .contracts import _PerformanceCalculatorContract


class _BaseMixin(_PerformanceCalculatorContract):
    """配置持有"""

    def __init__(self, config):
        """初始化绩效分析器

        Args:
            config: BacktestConfig 实例（为打破循环依赖不做类型注解）
        """
        self.config = config
