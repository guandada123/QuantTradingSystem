"""
Stock Insight 选股API路由（门面）
提供主板精选、理性10选股、ML增强扫描的API接口

实现拆分至：
- schemas.py：ScanRequest / ScanResult / LatestResult
- state.py：_scan_results / _scan_tasks 内存状态
- tasks.py：_execute_scan_task / _execute_real_time_scan / cleanup_old_scans
- routes.py：router 与各 API 端点（scan / results / latest / types / health）

外部导入路径 ``api.stock_insight.{router, ScanRequest, ScanResult, LatestResult,
cleanup_old_scans, _scan_results, _scan_tasks, logger}`` 保持不变。
"""

from shared.structured_log import get_logger

from .routes import (
    get_latest_scan_results,
    get_scan_result,
    get_scan_types,
    health_check,
    router,
    trigger_stock_scan,
)
from .schemas import LatestResult, ScanRequest, ScanResult
from .state import _scan_results, _scan_tasks
from .tasks import _execute_real_time_scan, _execute_scan_task, cleanup_old_scans

logger = get_logger(__name__)

__all__ = [
    "LatestResult",
    "ScanRequest",
    "ScanResult",
    "_execute_real_time_scan",
    "_execute_scan_task",
    "_scan_results",
    "_scan_tasks",
    "cleanup_old_scans",
    "get_latest_scan_results",
    "get_scan_result",
    "get_scan_types",
    "health_check",
    "logger",
    "router",
    "trigger_stock_scan",
]
