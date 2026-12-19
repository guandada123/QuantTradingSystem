"""positions 成本价/现价精度扩展到三位小数（Q3 账户镜像对齐）

Claw 实盘组合的 avg_cost 为三位小数（如 600584 85.476），ETF 现价也可能有
三位小数（如 588170 0.802）。原 numeric(10,2) 会在 17:10 同步入库时四舍五入，
导致镜像成本与真源不一致。本迁移仅扩展精度，不改写语义、不删除数据。

Revision ID: 008_position_price_precision
Revises: 007_evidence_log
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "008_position_price_precision"
down_revision = "007_evidence_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "positions",
        "cost_price",
        type_=sa.Numeric(10, 3),
        existing_type=sa.Numeric(10, 2),
        existing_nullable=False,
    )
    op.alter_column(
        "positions",
        "current_price",
        type_=sa.Numeric(10, 3),
        existing_type=sa.Numeric(10, 2),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "positions",
        "current_price",
        type_=sa.Numeric(10, 2),
        existing_type=sa.Numeric(10, 3),
        existing_nullable=True,
    )
    op.alter_column(
        "positions",
        "cost_price",
        type_=sa.Numeric(10, 2),
        existing_type=sa.Numeric(10, 3),
        existing_nullable=False,
    )
