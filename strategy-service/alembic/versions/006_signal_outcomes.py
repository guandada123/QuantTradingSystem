"""signal_outcomes 表 — 信号胜率对账（3-1b）

对 signal_log 的 BUY/SELL 信号按 daily_quote 结算 T+1/T+3/T+5；唯一约束
(signal_id, horizon_days) 幂等，新行情入库后由后台任务更新 pending → settled。

Revision ID: 006_signal_outcomes
Revises: 005_signal_log
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "006_signal_outcomes"
down_revision = "005_signal_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_outcomes",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("outcome_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("horizon_days", sa.Integer, nullable=False),
        sa.Column("trade_date", sa.Date, nullable=False),
        sa.Column("ts_code", sa.String(20), nullable=False),
        sa.Column("strategy_name", sa.String(50), nullable=False),
        sa.Column("strategy_version", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("confidence", sa.Numeric(6, 4), nullable=True),
        sa.Column("base_date", sa.Date, nullable=True),
        sa.Column("base_close", sa.Numeric(12, 4), nullable=True),
        sa.Column("settle_date", sa.Date, nullable=True),
        sa.Column("settle_close", sa.Numeric(12, 4), nullable=True),
        sa.Column("raw_return", sa.Numeric(12, 6), nullable=True),
        sa.Column("adjusted_return", sa.Numeric(12, 6), nullable=True),
        sa.Column("is_win", sa.Boolean, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("computed_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("signal_id", "horizon_days", name="uq_signal_outcome_signal_horizon"),
    )
    op.create_index("ix_signal_outcomes_signal_id", "signal_outcomes", ["signal_id"])
    op.create_index("ix_signal_outcomes_trade_date", "signal_outcomes", ["trade_date"])
    op.create_index(
        "ix_signal_outcomes_horizon_strategy", "signal_outcomes", ["horizon_days", "strategy_name"]
    )


def downgrade() -> None:
    op.drop_index("ix_signal_outcomes_horizon_strategy", table_name="signal_outcomes")
    op.drop_index("ix_signal_outcomes_trade_date", table_name="signal_outcomes")
    op.drop_index("ix_signal_outcomes_signal_id", table_name="signal_outcomes")
    op.drop_table("signal_outcomes")
