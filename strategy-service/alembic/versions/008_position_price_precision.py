"""positions 成本价/现价精度扩展到三位小数（Q3 账户镜像对齐）

Claw 实盘组合的 avg_cost 为三位小数（如 600584 85.476），ETF 现价也可能有
三位小数（如 588170 0.802）。原 numeric(10,2) 会在 17:10 同步入库时四舍五入，
导致镜像成本与真源不一致。本迁移仅扩展精度，不改写语义、不删除数据。

注意：视图 v_positions_summary 引用了 cost_price/current_price，PostgreSQL
不允许在视图依赖存在时直接 ALTER COLUMN TYPE，因此先 DROP VIEW，改列后按
docs/init.sql 的原定义重建视图。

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

_CREATE_POSITIONS_VIEW = """
CREATE OR REPLACE VIEW public.v_positions_summary AS
SELECT
    p.ts_code,
    s.name AS stock_name,
    p.direction,
    p.total_quantity,
    p.cost_price,
    p.current_price,
    p.market_value,
    p.profit_loss,
    p.profit_loss_ratio,
    p.days_held,
    p.opened_at
FROM public.positions p
JOIN public.stock_pool s ON p.ts_code::text = s.ts_code::text
WHERE p.total_quantity > 0
"""


def upgrade() -> None:
    op.execute("DROP VIEW IF EXISTS public.v_positions_summary")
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
    op.execute(_CREATE_POSITIONS_VIEW)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS public.v_positions_summary")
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
    op.execute(_CREATE_POSITIONS_VIEW)
