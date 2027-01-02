"""Durable per-assessment integrity snapshots for cross-client P1 state.

The in-memory AssessmentIntegrity composition is useful inside one request, but
it is not a shared source of truth for web, CLI, and worker processes. This
repository gives each assessment an atomic SQLite snapshot with optimistic
versioning so clients cannot silently overwrite one another.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .assessment_integrity import AssessmentIntegrity

_ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_ACTOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}$")


class AssessmentIntegrityConflict(RuntimeError):
    """Raised when a client writes an obsolete snapshot version."""


class AssessmentIntegrityStore:
    """Atomic SQLite persistence for AssessmentIntegrity snapshots."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @staticmethod
    def _validate_assessment_id(assessment_id: str) -> str:
        if not isinstance(assessment_id, str) or not _ASSESSMENT_ID_RE.fullmatch(assessment_id):
            raise ValueError("assessment_id must be a bounded identifier")
        return assessment_id

    @staticmethod
    def _validate_actor(actor: str) -> str:
        if not isinstance(actor, str) or not _ACTOR_RE.fullmatch(actor):
            raise ValueError("actor must be a bounded identifier")
        return actor

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS assessment_integrity_snapshots (
                    assessment_id TEXT PRIMARY KEY,
                    version INTEGER NOT NULL,
                    actor TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def snapshot(self, assessment_id: str) -> dict[str, Any]:
        assessment_id = self._validate_assessment_id(assessment_id)
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT version, actor, snapshot_json, updated_at "
                "FROM assessment_integrity_snapshots WHERE assessment_id=?",
                (assessment_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return {
                "assessment_id": assessment_id,
                "version": 0,
                "actor": None,
                "updated_at": None,
                "snapshot": AssessmentIntegrity().to_dict(),
            }
        try:
            raw = json.loads(row["snapshot_json"])
            integrity = AssessmentIntegrity.from_dict(raw)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError("persisted assessment integrity snapshot is invalid") from exc
        return {
            "assessment_id": assessment_id,
            "version": int(row["version"]),
            "actor": str(row["actor"]),
            "updated_at": float(row["updated_at"]),
            "snapshot": integrity.to_dict(),
        }

    def load(self, assessment_id: str) -> AssessmentIntegrity:
        return AssessmentIntegrity.from_dict(self.snapshot(assessment_id)["snapshot"])

    def save(
        self,
        assessment_id: str,
        integrity: AssessmentIntegrity,
        *,
        actor: str,
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        assessment_id = self._validate_assessment_id(assessment_id)
        actor = self._validate_actor(actor)
        if not isinstance(integrity, AssessmentIntegrity):
            raise TypeError("integrity must be an AssessmentIntegrity")
        if expected_version is not None and (
            isinstance(expected_version, bool)
            or not isinstance(expected_version, int)
            or expected_version < 0
        ):
            raise ValueError("expected_version must be a non-negative integer")
        snapshot_json = json.dumps(
            integrity.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT version FROM assessment_integrity_snapshots WHERE assessment_id=?",
                (assessment_id,),
            ).fetchone()
            current_version = int(row["version"]) if row else 0
            if expected_version is not None and expected_version != current_version:
                raise AssessmentIntegrityConflict(
                    f"assessment integrity version conflict: expected {expected_version}, "
                    f"current {current_version}"
                )
            next_version = current_version + 1
            conn.execute(
                """
                INSERT INTO assessment_integrity_snapshots
                    (assessment_id, version, actor, snapshot_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(assessment_id) DO UPDATE SET
                    version=excluded.version,
                    actor=excluded.actor,
                    snapshot_json=excluded.snapshot_json,
                    updated_at=excluded.updated_at
                """,
                (assessment_id, next_version, actor, snapshot_json, now),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.snapshot(assessment_id)
