"""data_fetcher 缓存工具：进程内内存缓存、TTL 与缓存目录。"""

import os

from cachetools import TTLCache

from shared.structured_log import get_logger

logger = get_logger("services.data_fetcher")

# 进程内共享内存缓存（所有 DataFetcher 实例共享）
_mem_cache: TTLCache = TTLCache(maxsize=256, ttl=3600)

# 缓存 TTL 默认值
_default_cache_ttl: int = 86400  # 1 天


def _mem_cache_key(prefix: str, ts_code: str, start_date: str, end_date: str) -> str:
    """生成内存缓存键"""
    sd = start_date.replace("-", "")
    ed = end_date.replace("-", "")
    return f"{prefix}:{ts_code}:{sd}:{ed}"


def _get_cache_ttl() -> int:
    """获取缓存 TTL（秒），优先从 settings 读取"""
    try:
        from core.config import settings

        ttl: int = settings.CACHE_TTL_SECONDS
        return ttl
    except (ImportError, AttributeError):
        return _default_cache_ttl


def _cache_dir() -> str:
    """获取缓存目录路径"""
    d = os.path.join(os.path.dirname(__file__), ".cache")
    os.makedirs(d, exist_ok=True)
    return d
