"""signal_log 表 — 信号账本（3-1a）

影子账本：不关联实盘账户、不对 stock_pool 建外键；idempotency_key 唯一保证幂等；
signal_id 由幂等键 UUIDv5 派生，run_id 标识一次报告批次。

Revision ID: 005_signal_log
Revises: 004_claw_qts_bridge
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "005_signal_log"
down_revision = "004_claw_qts_bridge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False, unique=True),
        sa.Column("trade_date", sa.Date, nullable=False),
        sa.Column("ts_code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(50), nullable=True),
        sa.Column("strategy_name", sa.String(50), nullable=False),
        sa.Column("strategy_version", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("confidence", sa.Numeric(6, 4), nullable=True),
        sa.Column("confidence_definition", sa.Text, nullable=False),
        sa.Column("raw_signal", sa.JSON, nullable=True),
        sa.Column("signal_status", sa.String(16), nullable=True),
        sa.Column("executable", sa.Boolean, nullable=True),
        sa.Column("input_asof", sa.DateTime, nullable=True),
        sa.Column("quote_source", sa.String(32), nullable=True),
        sa.Column("source", sa.String(20), nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_signal_log_run_id", "signal_log", ["run_id"])
    op.create_index("ix_signal_log_trade_date", "signal_log", ["trade_date"])
    op.create_index("ix_signal_log_ts_code", "signal_log", ["ts_code"])
    op.create_index(
        "ix_signal_log_trade_date_strategy", "signal_log", ["trade_date", "strategy_name"]
    )


def downgrade() -> None:
    op.drop_index("ix_signal_log_trade_date_strategy", table_name="signal_log")
    op.drop_index("ix_signal_log_ts_code", table_name="signal_log")
    op.drop_index("ix_signal_log_trade_date", table_name="signal_log")
    op.drop_index("ix_signal_log_run_id", table_name="signal_log")
    op.drop_table("signal_log")
