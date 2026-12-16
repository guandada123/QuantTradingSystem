"""数据质量监控 Prometheus 指标定义。"""

from prometheus_client import Counter, Gauge, Histogram

# 数据质量 Prometheus 指标
data_freshness_seconds = Gauge(
    "data_freshness_seconds", "Seconds since last successful data update", ["data_source"]
)
data_gap_count = Gauge("data_gap_count", "Number of detected data gaps", ["data_source", "symbol"])
data_anomaly_count = Counter(
    "data_anomaly_count",
    "Number of anomalous data points detected",
    ["data_source", "anomaly_type"],
)
data_quality_score = Gauge(
    "data_quality_score", "Overall data quality score (0-100)", ["data_source"]
)
data_update_latency = Histogram(
    "data_update_latency_seconds", "Data update operation latency", ["data_source"]
)

# 数据源状态
source_online = Gauge("data_source_online", "Data source online status (1=online)", ["source_name"])
