"""Persistent finding-to-traffic relationships (A102)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path


class FindingTrafficLinkStore:
    """SQLite-backed many-to-many link store between findings and traffic records."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS finding_traffic_links (
                    finding_id TEXT NOT NULL,
                    traffic_record_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (finding_id, traffic_record_id)
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def link(self, *, finding_id: str, traffic_record_id: str, role: str = "supporting") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO finding_traffic_links (finding_id, traffic_record_id, role, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (finding_id, traffic_record_id, role, time.time()),
            )

    def traffic_for_finding(self, finding_id: str) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT traffic_record_id, role FROM finding_traffic_links WHERE finding_id = ? ORDER BY created_at ASC",
                (finding_id,),
            ).fetchall()
        return [{"traffic_record_id": r["traffic_record_id"], "role": r["role"]} for r in rows]
