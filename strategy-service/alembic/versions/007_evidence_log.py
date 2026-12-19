"""evidence_log 表 — 点时证据账本（5-1）

与 signal_log 共享稳定 signal_id（逻辑引用，不建外键），记录信号输入证据快照：
point_in_time / pit_status / 原文样本 raw_sample / content_hash 可回源核对。

Revision ID: 007_evidence_log
Revises: 006_signal_outcomes
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "007_evidence_log"
down_revision = "006_signal_outcomes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evidence_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("evidence_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("dedupe_key", sa.String(64), nullable=False, unique=True),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("trade_date", sa.Date, nullable=True),
        sa.Column("ts_code", sa.String(20), nullable=True),
        sa.Column("evidence_type", sa.String(32), nullable=False),
        sa.Column("claim", sa.String(200), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("source_ref", sa.String(255), nullable=True),
        sa.Column("point_in_time", sa.DateTime, nullable=True),
        sa.Column("pit_status", sa.String(16), nullable=False),
        sa.Column("captured_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("raw_sample", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_evidence_log_signal_id", "evidence_log", ["signal_id"])
    op.create_index("ix_evidence_log_trade_date", "evidence_log", ["trade_date"])
    op.create_index("ix_evidence_log_ts_code", "evidence_log", ["ts_code"])
    op.create_index(
        "ix_evidence_log_type_trade_date", "evidence_log", ["evidence_type", "trade_date"]
    )


def downgrade() -> None:
    op.drop_index("ix_evidence_log_type_trade_date", table_name="evidence_log")
    op.drop_index("ix_evidence_log_ts_code", table_name="evidence_log")
    op.drop_index("ix_evidence_log_trade_date", table_name="evidence_log")
    op.drop_index("ix_evidence_log_signal_id", table_name="evidence_log")
    op.drop_table("evidence_log")
