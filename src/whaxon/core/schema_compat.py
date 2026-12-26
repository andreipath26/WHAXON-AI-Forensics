"""Database schema compatibility and index verification (A224, A226, A229)."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def verify_sqlite_schema_and_indexes(
    db_path: str | Path,
    *,
    required_tables: tuple[str, ...],
    required_indexes: tuple[str, ...] = (),
) -> dict[str, object]:
    """Verify required tables and indexes exist in a SQLite database."""
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"database not found: {path}")
    conn = sqlite3.connect(path)
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        indexes = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
    finally:
        conn.close()

    missing_tables = sorted(t for t in required_tables if t not in tables)
    missing_indexes = sorted(i for i in required_indexes if i not in indexes)
    return {
        "ok": not missing_tables and not missing_indexes,
        "missing_tables": missing_tables,
        "missing_indexes": missing_indexes,
    }
