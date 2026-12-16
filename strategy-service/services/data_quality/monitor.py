"""DataQualityMonitor 门面类与全局实例。"""

from .monitor_base import _MonitorBase
from .monitor_checks import _MonitorChecksMixin
from .monitor_probes import _MonitorProbesMixin


class DataQualityMonitor(_MonitorBase, _MonitorProbesMixin, _MonitorChecksMixin):
    """数据质量监控器"""


# 全局实例
monitor = DataQualityMonitor()
