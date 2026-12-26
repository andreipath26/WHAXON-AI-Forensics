"""Persistent conversation context store (A026)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any


class ConversationStore:
    """SQLite-backed conversation turn store with bounded window retrieval."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def append(self, *, session_id: str, role: str, content: str) -> None:
        if role not in {"system", "user", "assistant"}:
            raise ValueError(f"unsupported role: {role!r}")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversation_turns (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, role, content, time.time()),
            )

    def recent_turns(self, session_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM conversation_turns WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, max(1, limit)),
            ).fetchall()
        return [
            {"role": r["role"], "content": r["content"], "created_at": float(r["created_at"])}
            for r in reversed(rows)
        ]
