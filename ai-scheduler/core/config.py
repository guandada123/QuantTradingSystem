"""
AI调度器微服务配置
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../.env",
        env_file_encoding="utf-8",
        extra="ignore",  # 忽略其他服务的环境变量，只提取本模块定义的字段
    )

    # 服务配置
    SERVICE_NAME: str = "ai-scheduler"
    SERVICE_HOST: str = "0.0.0.0"
    SERVICE_PORT: int = 8002
    DEBUG: bool = False

    # 数据库
    DATABASE_URL: str = ""  # 必须通过 .env 或环境变量设置，不允许默认凭证
    REDIS_URL: str = "redis://localhost:6379/0"

    # Redis Sentinel 高可用（非空时优先于 REDIS_URL）
    REDIS_SENTINEL_HOSTS: str = ""
    REDIS_SENTINEL_SERVICE_NAME: str = "mymaster"
    REDIS_SENTINEL_SOCKET_TIMEOUT: float = 0.1

    # AI模型
    DEEPSEEK_API_KEY: str | None = None
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    DEEPSEEK_MODEL: str = "deepseek-chat"
    # OpenCode Go 端点（compose 把 *_MODEL 映射到 DEEPSEEK_MODEL；此字段供直连/审计读取）
    OPENCODE_GO_MODEL: str = "deepseek-v4.1-flash"

    # 下游服务
    STRATEGY_SERVICE_URL: str = "http://strategy-service:8000"
    EXECUTION_SERVICE_URL: str = "http://execution-service:8001"
    # 调用 strategy-service 的 X-API-Key（与 strategy-service 的 API_KEYS 同源；空则不带头）
    STRATEGY_SERVICE_API_KEY: str | None = None

    # 飞书告警
    FEISHU_WEBHOOK: str | None = None
    HEALTH_CHECK_INTERVAL: int = 300  # 5 minutes
    # 探活加固（2026-11-24）：单次超时即判 CRITICAL 会把单拍抖动放大成「服务宕机」
    HEALTH_CHECK_TIMEOUT: float = 10.0  # 单次探活超时（秒）
    HEALTH_CHECK_RETRIES: int = 1  # 单拍内失败重试次数（0=不重试）
    HEALTH_CHECK_RETRY_DELAY: float = 2.0  # 重试间隔（秒）

    # 调度参数
    SCAN_INTERVAL_MINUTES: int = 30
    MAX_CANDIDATES: int = 100
    AI_TIMEOUT_SECONDS: int = 30


settings = Settings()
