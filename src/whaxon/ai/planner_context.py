"""Persistent planner context (A015): SQLite-backed planner state checkpoints."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class PlannerContextStore:
    """Persists planner phase, step, and decision history across restarts."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS planner_context (
                    mission_id TEXT PRIMARY KEY,
                    phase TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    decisions_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def save_checkpoint(
        self,
        *,
        mission_id: str,
        phase: str,
        step: int,
        decisions: list[dict[str, Any]],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO planner_context (mission_id, phase, step, decisions_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(mission_id) DO UPDATE SET
                    phase = excluded.phase,
                    step = excluded.step,
                    decisions_json = excluded.decisions_json,
                    updated_at = excluded.updated_at
                """,
                (mission_id, phase, int(step), json.dumps(decisions, sort_keys=True), time.time()),
            )

    def load_checkpoint(self, mission_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM planner_context WHERE mission_id = ?", (mission_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "mission_id": row["mission_id"],
            "phase": row["phase"],
            "step": int(row["step"]),
            "decisions": json.loads(row["decisions_json"]),
            "updated_at": float(row["updated_at"]),
        }
