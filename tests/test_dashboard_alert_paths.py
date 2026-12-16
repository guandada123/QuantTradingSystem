"""dashboard 告警页 API 路径与失败处理回归测试。

原实现把 health-monitor 端点拼在 /api/v1/scheduler 下（经 nginx 路由到 ai-scheduler 后 404），
且 app.spa.js 测试告警恒 Toast.success。四份文件（源 + dist 构建产物）须保持一致。
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ALERT_FILES = [
    "dashboard/js/alerts.js",
    "dashboard/dist/js/alerts.js",
    "dashboard/app.spa.js",
    "dashboard/dist/app.spa.js",
]


def test_alert_files_use_health_monitor_endpoint():
    for rel in ALERT_FILES:
        src = (REPO / rel).read_text(encoding="utf-8")
        assert "/api/v1/health-monitor" in src, rel
        assert "AI_SCHEDULER_BASE" not in src, rel
        assert "/api/v1/scheduler/health-monitor" not in src, rel


def test_alert_files_handle_send_failure_with_http_status():
    for rel in ALERT_FILES:
        src = (REPO / rel).read_text(encoding="utf-8")
        assert "服务返回 HTTP" in src, rel
