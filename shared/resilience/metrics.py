"""弹性模块 Prometheus 指标（prometheus_client 可选依赖，缺失时静默降级）。"""

# Prometheus metrics (lazy import — only if prometheus_client is installed)
try:
    from prometheus_client import Counter, Gauge

    _CB_STATE = Gauge(
        "circuit_breaker_state",
        "Circuit breaker state (0=CLOSED, 1=OPEN, 2=HALF_OPEN)",
        ["name"],
    )
    _CB_FAILURES = Counter(
        "circuit_breaker_failures_total",
        "Total failures recorded by circuit breaker",
        ["name"],
    )
    _RETRY_ATTEMPTS = Counter(
        "retry_attempts_total",
        "Total retry attempts",
        ["func"],
    )
    _HAS_PROMETHEUS = True
except ImportError:
    _HAS_PROMETHEUS = False
