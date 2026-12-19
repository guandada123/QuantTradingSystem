"""Guard: positions cost/current price columns keep three-decimal precision.

Claw real-account holdings use three-decimal avg_cost (e.g. 600584 85.476)
and ETF prices such as 0.802; numeric(10,2) rounds them during the 17:10 sync.
"""

from __future__ import annotations

from pathlib import Path

from models.models import Position

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_position_price_columns_keep_three_decimals() -> None:
    table = Position.__table__
    for column_name in ("cost_price", "current_price"):
        column_type = table.c[column_name].type
        assert column_type.precision == 10
        assert column_type.scale == 3


def test_precision_migration_and_sql_document_both_widen_columns() -> None:
    alembic_file = (
        _REPO_ROOT / "strategy-service" / "alembic" / "versions" / "008_position_price_precision.py"
    )
    sql_file = _REPO_ROOT / "docs" / "migrations" / "2026-12-20_position_price_precision.sql"
    alembic_text = alembic_file.read_text(encoding="utf-8")
    sql_text = sql_file.read_text(encoding="utf-8")
    assert 'revision = "008_position_price_precision"' in alembic_text
    assert 'down_revision = "007_evidence_log"' in alembic_text
    assert "Numeric(10, 3)" in alembic_text
    assert "DROP VIEW IF EXISTS public.v_positions_summary" in alembic_text
    assert "v_positions_summary" in sql_text
    assert "DROP VIEW IF EXISTS public.v_positions_summary" in sql_text
    assert "CREATE OR REPLACE VIEW public.v_positions_summary" in sql_text
    assert "cost_price TYPE numeric(10,3)" in sql_text
    assert "current_price TYPE numeric(10,3)" in sql_text
