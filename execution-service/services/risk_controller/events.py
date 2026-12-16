"""RiskController 事件 mixin：风险事件落库/查询与结果构造。"""

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import text

from .contracts import _RiskControllerContract

logger = logging.getLogger("services.risk_controller")


class _EventsMixin(_RiskControllerContract):
    """风险事件落库/查询与结果构造"""

    def log_risk_event(
        self,
        event_type: str,
        severity: str,
        ts_code: str | None = None,
        description: str | None = None,
        action_taken: str | None = None,
        threshold_value: float | None = None,
        actual_value: float | None = None,
    ):
        """将风险事件写入 risk_events 表"""
        if not self.db:
            logger.warning(f"风险事件(无DB): [{severity}] {event_type} - {description}")
            return

        self.db.execute(
            text("""
            INSERT INTO risk_events (event_type, severity, ts_code, account_id,
                                     description, threshold_value, actual_value, action_taken, created_at)
            VALUES (:etype, :severity, :tc, :aid, :desc, :thresh, :actual, :action, CURRENT_TIMESTAMP)
        """),
            {
                "etype": event_type,
                "severity": severity,
                "tc": ts_code,
                "aid": self.account_id,
                "desc": description,
                "thresh": threshold_value,
                "actual": actual_value,
                "action": action_taken,
            },
        )
        self.db.commit()
        # 已提交的事件不能因指标失败被调用方当成写库失败而重试。
        try:
            from core.risk_metrics import risk_events_total

            risk_events_total.labels(event_type=event_type, level=severity).inc()
        except Exception:
            logger.exception("风险事件已提交，但计数失败: %s", event_type)
        logger.info(f"风险事件记录: [{severity}] {event_type} {ts_code or ''} - {description}")

    def get_risk_events(self, limit: int = 20) -> list[dict[str, Any]]:
        """查询风险事件列表"""
        if not self.db:
            return []

        rows = (
            self.db.execute(
                text("""
            SELECT event_type, severity, ts_code, description, action_taken,
                   threshold_value, actual_value, is_resolved, created_at
            FROM risk_events WHERE account_id = :aid
            ORDER BY created_at DESC LIMIT :limit
        """),
                {"aid": self.account_id, "limit": limit},
            )
            .mappings()
            .fetchall()
        )

        return [dict(r) for r in rows]

    def _build_result(self, risks: list[str]) -> dict[str, Any]:
        """构建风控检查结果"""
        risk_level = "HIGH" if len(risks) > 1 else ("MEDIUM" if len(risks) == 1 else "LOW")
        allowed = risk_level != "HIGH"
        return {
            "allowed": allowed,
            "risk_level": risk_level,
            "risks": risks,
            "recommendation": "PASS" if allowed else "BLOCK",
            "timestamp": datetime.now().isoformat(),
        }
