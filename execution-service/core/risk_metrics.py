"""执行服务风险指标：入口和控制器共用，业务层不导入应用入口。"""

from prometheus_client import Counter

risk_events_total = Counter(
    "risk_events_total", "Risk events committed by this service", ["event_type", "level"]
)
