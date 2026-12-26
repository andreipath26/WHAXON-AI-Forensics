"""Durable archive transaction journal and interrupted restore recovery (A213, A215, A223)."""
from __future__ import annotations

import shutil
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

JOURNAL_STATES = frozenset({
    "pending",
    "uploaded",
    "verified",
    "restoring",
    "restored",
    "aborted",
})


class ArchiveJournalError(ValueError):
    """Raised when an archive journal transition is invalid."""


@dataclass(frozen=True)
class ArchiveTransaction:
    tx_id: str
    assessment_id: str
    operation: str  # "archive" | "restore"
    status: str
    staging_dir: str
    error: str


class ArchiveTransactionJournal:
    """SQLite-backed journal enabling recovery of interrupted archive/restore operations."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS archive_journal (
                    tx_id TEXT PRIMARY KEY,
                    assessment_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    staging_dir TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def begin(
        self,
        *,
        assessment_id: str,
        operation: str,
        staging_dir: str | Path,
        initial_status: str = "pending",
    ) -> str:
        if operation not in {"archive", "restore"}:
            raise ArchiveJournalError(f"unsupported operation: {operation!r}")
        if initial_status not in JOURNAL_STATES:
            raise ArchiveJournalError(f"invalid status: {initial_status!r}")
        tx_id = uuid.uuid4().hex
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO archive_journal (
                    tx_id, assessment_id, operation, status, staging_dir, error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '', ?, ?)
                """,
                (tx_id, assessment_id, operation, initial_status, str(staging_dir), now, now),
            )
        return tx_id

    def transition(self, tx_id: str, *, status: str, error: str = "") -> None:
        if status not in JOURNAL_STATES:
            raise ArchiveJournalError(f"invalid status: {status!r}")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE archive_journal SET status = ?, error = ?, updated_at = ? WHERE tx_id = ?",
                (status, error, time.time(), tx_id),
            )
            if cur.rowcount == 0:
                raise ArchiveJournalError(f"unknown journal transaction: {tx_id}")

    def recover_interrupted(self) -> list[str]:
        """Abort interrupted pending/restoring transactions and clean partial staging dirs (A215)."""
        recovered: list[str] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT tx_id, staging_dir FROM archive_journal WHERE status IN ('pending', 'restoring')"
            ).fetchall()
            for row in rows:
                stage = Path(row["staging_dir"])
                if stage.exists() and stage.is_dir():
                    shutil.rmtree(stage, ignore_errors=True)
                conn.execute(
                    "UPDATE archive_journal SET status = 'aborted', error = 'interrupted_recovery', updated_at = ? WHERE tx_id = ?",
                    (time.time(), row["tx_id"]),
                )
                recovered.append(row["tx_id"])
        return recovered

    def get(self, tx_id: str) -> ArchiveTransaction | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM archive_journal WHERE tx_id = ?", (tx_id,)
            ).fetchone()
        if row is None:
            return None
        return ArchiveTransaction(
            tx_id=row["tx_id"],
            assessment_id=row["assessment_id"],
            operation=row["operation"],
            status=row["status"],
            staging_dir=row["staging_dir"],
            error=row["error"],
        )
