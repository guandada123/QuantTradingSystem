"""Stock Insight API 内存状态（扫描结果与后台任务表）。"""

from typing import Any

# 内存存储扫描结果（生产环境应使用Redis）
_scan_results: dict[str, dict[str, Any]] = {}
_scan_tasks: dict[str, Any] = {}
