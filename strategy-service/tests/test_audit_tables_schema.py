"""Guard: audit-only tables remain documented in migration SQL and init.sql."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SQL_FILE = _REPO_ROOT / "docs" / "migrations" / "2026-12-20_audit_tables.sql"
_INIT_FILE = _REPO_ROOT / "docs" / "init.sql"

_QUARANTINE_COLUMNS = (
    "trade_id",
    "order_id",
    "correction_id",
    "quarantined_at",
    "reason",
    "account_id",
)
_CORRECTION_COLUMNS = (
    "trade_ids",
    "pre_state",
    "post_state",
    "reversed_at",
    "reversal_reason",
)


def test_audit_tables_migration_sql_is_idempotent_and_complete() -> None:
    sql = _SQL_FILE.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS public.trades_quarantine" in sql
    assert "CREATE TABLE IF NOT EXISTS public.trade_corrections" in sql
    assert "PRIMARY KEY (correction_id, id)" in sql
    assert "PRIMARY KEY (correction_id)" in sql
    for column in _QUARANTINE_COLUMNS + _CORRECTION_COLUMNS:
        assert column in sql


def test_init_sql_documents_both_audit_tables() -> None:
    init_sql = _INIT_FILE.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS trades_quarantine" in init_sql
    assert "CREATE TABLE IF NOT EXISTS trade_corrections" in init_sql
    for column in _QUARANTINE_COLUMNS + _CORRECTION_COLUMNS:
        assert column in init_sql
