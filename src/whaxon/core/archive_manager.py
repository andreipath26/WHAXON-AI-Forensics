"""Archive lifecycle manager: catalog search, idempotent delete, orphan cleanup, retention, diagnostics (A216-A222)."""
from __future__ import annotations

import hashlib
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ArchiveCatalogEntry:
    archive_id: str
    assessment_id: str
    file_path: str
    size_bytes: int
    sha256: str
    created_at: float
    retention_days: int


class ArchiveCatalogManager:
    """Manages archive metadata, idempotent deletion, orphan cleanup, and retention."""

    def __init__(self, db_path: str | Path, archive_dir: str | Path) -> None:
        self.db_path = Path(db_path)
        self.archive_dir = Path(archive_dir).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS archive_catalog (
                    archive_id TEXT PRIMARY KEY,
                    assessment_id TEXT NOT NULL,
                    file_path TEXT NOT NULL UNIQUE,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    retention_days INTEGER NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def register_archive(
        self,
        *,
        assessment_id: str,
        file_path: str | Path,
        retention_days: int = 90,
        created_at: float | None = None,
    ) -> ArchiveCatalogEntry:
        path = Path(file_path).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"archive file not found: {path}")
        raw = path.read_bytes()
        aid = uuid.uuid4().hex[:16]
        ts = float(created_at if created_at is not None else time.time())
        digest = hashlib.sha256(raw).hexdigest()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO archive_catalog (
                    archive_id, assessment_id, file_path, size_bytes, sha256, created_at, retention_days
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, assessment_id, str(path), len(raw), digest, ts, int(retention_days)),
            )
        return ArchiveCatalogEntry(
            archive_id=aid,
            assessment_id=assessment_id,
            file_path=str(path),
            size_bytes=len(raw),
            sha256=digest,
            created_at=ts,
            retention_days=int(retention_days),
        )

    def search(self, *, assessment_id: str | None = None) -> list[ArchiveCatalogEntry]:
        with self._connect() as conn:
            if assessment_id:
                rows = conn.execute(
                    "SELECT * FROM archive_catalog WHERE assessment_id = ? ORDER BY created_at DESC",
                    (assessment_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM archive_catalog ORDER BY created_at DESC"
                ).fetchall()
        return [
            ArchiveCatalogEntry(
                archive_id=r["archive_id"],
                assessment_id=r["assessment_id"],
                file_path=r["file_path"],
                size_bytes=int(r["size_bytes"]),
                sha256=r["sha256"],
                created_at=float(r["created_at"]),
                retention_days=int(r["retention_days"]),
            )
            for r in rows
        ]

    def delete_idempotent(self, archive_id: str) -> bool:
        """Delete archive record and file if present; returns True if deleted, False if already absent (A217)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT file_path FROM archive_catalog WHERE archive_id = ?", (archive_id,)
            ).fetchone()
            if row is None:
                return False
            path = Path(row["file_path"])
            if path.exists() and path.is_file():
                path.unlink()
            conn.execute("DELETE FROM archive_catalog WHERE archive_id = ?", (archive_id,))
            return True

    def cleanup_orphans(self) -> list[str]:
        """Remove unindexed .tar.gz / .tmp files in archive_dir (A216)."""
        with self._connect() as conn:
            indexed = {
                str(Path(r["file_path"]).resolve())
                for r in conn.execute("SELECT file_path FROM archive_catalog").fetchall()
            }
        removed: list[str] = []
        for candidate in sorted(self.archive_dir.iterdir()):
            if candidate.is_file() and str(candidate.resolve()) not in indexed:
                if candidate.name.endswith(".tmp") or candidate.name.endswith(".tar.gz"):
                    candidate.unlink()
                    removed.append(candidate.name)
        return removed

    def enforce_retention(self, *, now: float | None = None) -> list[str]:
        """Delete archives older than their retention_days policy (A222)."""
        cutoff_now = float(now if now is not None else time.time())
        expired_ids: list[str] = []
        for entry in self.search():
            age_seconds = cutoff_now - entry.created_at
            if age_seconds > entry.retention_days * 86400:
                if self.delete_idempotent(entry.archive_id):
                    expired_ids.append(entry.archive_id)
        return expired_ids

    def statistics(self) -> dict[str, Any]:
        entries = self.search()
        return {
            "archive_count": len(entries),
            "total_bytes": sum(e.size_bytes for e in entries),
            "archive_dir_writable": self.archive_dir.is_dir(),
        }
