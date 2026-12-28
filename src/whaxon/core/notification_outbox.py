"""Durable user-facing notification outbox (A231) and delivery verification (A275)."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .mcp_client import MCPSecurityError, validate_mcp_endpoint


class NotificationTargetError(ValueError):
    """Raised when a notification destination violates security policy."""


@dataclass(frozen=True)
class OutboxItem:
    outbox_id: str
    channel: str
    destination: str
    event_type: str
    payload: dict[str, Any]
    status: str  # "pending" | "delivered" | "dead_letter"
    attempts: int
    max_attempts: int
    last_error: str


class NotificationOutbox:
    """SQLite-backed durable notification outbox with bounded retries."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notification_outbox (
                    outbox_id TEXT PRIMARY KEY,
                    channel TEXT NOT NULL,
                    destination TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def enqueue(
        self,
        *,
        channel: str,
        destination: str,
        event_type: str,
        payload: dict[str, Any],
        max_attempts: int = 3,
        allow_loopback_http: bool = False,
    ) -> str:
        if channel in {"webhook", "slack", "siem", "ticket"}:
            try:
                destination = validate_mcp_endpoint(
                    destination, allow_loopback_http=allow_loopback_http
                )
            except MCPSecurityError as exc:
                raise NotificationTargetError(str(exc)) from exc
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")

        outbox_id = uuid.uuid4().hex
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notification_outbox (
                    outbox_id, channel, destination, event_type,
                    payload_json, status, attempts, max_attempts,
                    last_error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, '', ?, ?)
                """,
                (
                    outbox_id,
                    channel,
                    destination,
                    event_type,
                    json.dumps(payload, sort_keys=True),
                    max_attempts,
                    now,
                    now,
                ),
            )
        return outbox_id

    def list_items(self, *, status: str | None = None) -> list[OutboxItem]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM notification_outbox WHERE status = ? ORDER BY created_at ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM notification_outbox ORDER BY created_at ASC"
                ).fetchall()
        return [
            OutboxItem(
                outbox_id=row["outbox_id"],
                channel=row["channel"],
                destination=row["destination"],
                event_type=row["event_type"],
                payload=json.loads(row["payload_json"]),
                status=row["status"],
                attempts=int(row["attempts"]),
                max_attempts=int(row["max_attempts"]),
                last_error=row["last_error"],
            )
            for row in rows
        ]

    def dispatch_pending(
        self,
        sender: Callable[[OutboxItem], None],
        *,
        limit: int | None = None,
    ) -> dict[str, int]:
        """Attempt delivery for all pending items, transitioning exhausted items to dead_letter."""
        delivered = 0
        retried = 0
        dead_lettered = 0
        items = self.list_items(status="pending")
        if limit is not None:
            items = items[:max(0, limit)]
        for item in items:
            now = time.time()
            try:
                sender(item)
            except Exception as exc:
                attempts = item.attempts + 1
                new_status = "dead_letter" if attempts >= item.max_attempts else "pending"
                if new_status == "dead_letter":
                    dead_lettered += 1
                else:
                    retried += 1
                with self._connect() as conn:
                    conn.execute(
                        """
                        UPDATE notification_outbox
                        SET attempts = ?, status = ?, last_error = ?, updated_at = ?
                        WHERE outbox_id = ?
                        """,
                        (attempts, new_status, str(exc)[:500], now, item.outbox_id),
                    )
            else:
                delivered += 1
                with self._connect() as conn:
                    conn.execute(
                        """
                        UPDATE notification_outbox
                        SET attempts = ?, status = 'delivered', last_error = '', updated_at = ?
                        WHERE outbox_id = ?
                        """,
                        (item.attempts + 1, now, item.outbox_id),
                    )
        return {
            "delivered": delivered,
            "retried": retried,
            "dead_lettered": dead_lettered,
        }
