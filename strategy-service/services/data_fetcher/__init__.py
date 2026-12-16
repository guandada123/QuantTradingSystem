"""
多源数据获取模块（门面）
支持多源降级策略（腾讯财经 → 东方财富 → DataService），
内置进程级内存缓存（TTLCache）和文件缓存。

负责：
- K线历史行情获取（腾讯财经 API，最稳定，无需 Token）
- 东方财富 K 线获取（HTTPS 备份源）
- 多源降级获取逻辑
- 基准指数数据获取（腾讯 + AKShare 兜底）

实现拆分至：
- constants.py：腾讯/东方财富 API 基址与兼容别名
- cache.py：_mem_cache / _mem_cache_key / _get_cache_ttl / _cache_dir
- db.py：_local_db_fresh / _fetch_kline_from_db
- probe.py：数据源可用性探测（_probe_* / source_is_up / _source_probe_cache）
- tencent.py：fetch_kline_tencent
- eastmoney.py：fetch_kline_eastmoney
- fetcher.py：DataFetcher（多源降级）

各子模块 logger 显式命名为 ``services.data_fetcher``，与拆分前日志上下文一致。
门面保留 json / os / time / urllib 模块引用，兼容既有
``patch("services.data_fetcher.os.path.*")`` / ``json.dump`` / ``time.sleep`` 打桩路径。
外部导入路径 ``services.data_fetcher.{DataFetcher, fetch_kline_*, _mem_cache, ...}`` 保持不变。
"""

from __future__ import annotations

import json
import os
import time
import urllib.request

from shared.structured_log import get_logger

from .cache import _cache_dir, _default_cache_ttl, _get_cache_ttl, _mem_cache, _mem_cache_key
from .constants import (
    _EASTMONEY_BASE,
    _EASTMONEY_BASE_URL,
    _TENCENT_BASE,
    _TENCENT_BASE_URL,
    _TENCENT_HOSTS,
)
from .db import _DB_FRESHNESS, _MIN_ROWS_COMPLETE_DAY, _fetch_kline_from_db, _local_db_fresh
from .eastmoney import fetch_kline_eastmoney
from .fetcher import DataFetcher
from .probe import (
    _SOURCE_PROBE_SAMPLE,
    _SOURCE_PROBE_TTL,
    _probe_eastmoney,
    _probe_window,
    _raw_probe,
    _source_probe_cache,
    source_is_up,
)
from .tencent import fetch_kline_tencent

logger = get_logger(__name__)

__all__ = [
    "DataFetcher",
    "_DB_FRESHNESS",
    "_EASTMONEY_BASE",
    "_EASTMONEY_BASE_URL",
    "_MIN_ROWS_COMPLETE_DAY",
    "_SOURCE_PROBE_SAMPLE",
    "_SOURCE_PROBE_TTL",
    "_TENCENT_BASE",
    "_TENCENT_BASE_URL",
    "_TENCENT_HOSTS",
    "_cache_dir",
    "_default_cache_ttl",
    "_fetch_kline_from_db",
    "_get_cache_ttl",
    "_local_db_fresh",
    "_mem_cache",
    "_mem_cache_key",
    "_probe_eastmoney",
    "_probe_window",
    "_raw_probe",
    "_source_probe_cache",
    "fetch_kline_eastmoney",
    "fetch_kline_tencent",
    "json",
    "logger",
    "os",
    "source_is_up",
    "time",
    "urllib",
]
