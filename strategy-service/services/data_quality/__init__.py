"""
数据质量监控服务（门面）
检查行情数据新鲜度、完整性、异常值，通过 Prometheus 指标暴露

实现拆分至：
- metrics.py：Prometheus 指标定义（data_freshness_seconds / data_gap_count /
  data_anomaly_count / data_quality_score / data_update_latency / source_online）
- models.py：DataQualityRule 规则定义、_Probe 库探测状态
- probes.py：_IDENT_RE / DATA_SOURCE_PROBE_TIMEOUT / _probe_akshare_online / _coerce_ts
- contracts.py：跨 mixin 成员声明（仅供类型检查）
- monitor_base.py：_MonitorBase（_now / _today / __init__ / 交易日历判定 / mark_update）
- monitor_probes.py：_MonitorProbesMixin（check_data_source_online / _probe_latest /
  _probe_completeness / check_freshness）
- monitor_checks.py：_MonitorChecksMixin（check_gaps / check_anomalies / run_check / run_loop）
- monitor.py：DataQualityMonitor 门面类 + 全局实例 monitor

外部导入路径 ``services.data_quality.{monitor, DataQualityMonitor, DataQualityRule, _Probe,
_coerce_ts, ...}`` 保持不变。
"""

import logging

from .metrics import (
    data_anomaly_count,
    data_freshness_seconds,
    data_gap_count,
    data_quality_score,
    data_update_latency,
    source_online,
)
from .models import DataQualityRule, _Probe
from .monitor import DataQualityMonitor, monitor
from .probes import (
    _IDENT_RE,
    DATA_SOURCE_PROBE_TIMEOUT,
    _coerce_ts,
    _probe_akshare_online,
)

logger = logging.getLogger("data-quality")

__all__ = [
    "DATA_SOURCE_PROBE_TIMEOUT",
    "DataQualityMonitor",
    "DataQualityRule",
    "_IDENT_RE",
    "_Probe",
    "_coerce_ts",
    "_probe_akshare_online",
    "data_anomaly_count",
    "data_freshness_seconds",
    "data_gap_count",
    "data_quality_score",
    "data_update_latency",
    "logger",
    "monitor",
    "source_online",
]
