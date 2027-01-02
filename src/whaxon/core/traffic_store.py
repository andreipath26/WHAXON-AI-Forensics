"""Integrated HTTP traffic capture, compression, searchable index, and archival (A093, A098-A101, A104, A180)."""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .sensitive_redaction import is_sensitive_name, redact_text, redact_url

_METHOD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,15}$")


def _validate_assessment_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > 256
        or any(ord(char) < 33 or ord(char) == 127 for char in value)
    ):
        raise ValueError("assessment_id must be a stable, non-empty identifier")
    return value


def _validate_headers(value: object, label: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    if len(value) > 512:
        raise ValueError(f"{label} has too many entries")
    result: dict[str, str] = {}
    for key, item in value.items():
        if (
            not isinstance(key, str)
            or not key.strip()
            or any(ord(char) < 33 or ord(char) == 127 for char in key)
            or not isinstance(item, str)
            or any(ord(char) in {10, 13} for char in item)
        ):
            raise ValueError(f"{label} contains an invalid header")
        result[key] = item
    return result


def _validate_url(value: object) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 8192:
        raise ValueError("url must be a non-empty URL")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
    except ValueError as exc:
        raise ValueError("url is malformed") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or not hostname:
        raise ValueError("url must be an absolute HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("url must not contain embedded credentials")
    return value


@dataclass(frozen=True)
class TrafficRecord:
    record_id: str
    assessment_id: str
    method: str
    url: str
    host: str
    status_code: int
    req_headers: dict[str, str]
    resp_headers: dict[str, str]
    req_body: bytes
    resp_body: bytes
    captured_at: float
    archived_at: float | None = None


def _redact_headers(headers: dict[str, str] | None) -> dict[str, str]:
    return {
        k: ("[REDACTED]" if is_sensitive_name(k) else v)
        for k, v in (headers or {}).items()
    }


def _redact_body(body: bytes) -> bytes:
    """Redact textual credentials before traffic reaches durable storage."""
    if not isinstance(body, bytes):
        raise TypeError("traffic bodies must be bytes")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        # Binary captures are preserved byte-for-byte; their metadata and
        # textual previews remain bounded by the inspection layer.
        return body
    return redact_text(text).encode("utf-8")


class TrafficStore:
    """SQLite-backed HTTP traffic capture with zlib compression and search."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._listeners: list[Callable[[TrafficRecord], None]] = []
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS http_traffic (
                    record_id TEXT PRIMARY KEY,
                    assessment_id TEXT NOT NULL,
                    method TEXT NOT NULL,
                    url TEXT NOT NULL,
                    host TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    req_headers_json TEXT NOT NULL,
                    resp_headers_json TEXT NOT NULL,
                    req_body_zlib BLOB NOT NULL,
                    resp_body_zlib BLOB NOT NULL,
                    captured_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_traffic_host_status ON http_traffic (host, status_code)"
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(http_traffic)")}
            if "archived_at" not in columns:
                conn.execute("ALTER TABLE http_traffic ADD COLUMN archived_at REAL")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_traffic_assessment_archived "
                "ON http_traffic (assessment_id, archived_at, captured_at)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def subscribe(self, listener: Callable[[TrafficRecord], None]) -> None:
        """Register a streaming listener for captured HTTP traffic (A098)."""
        self._listeners.append(listener)

    def capture(
        self,
        *,
        assessment_id: str,
        method: str,
        url: str,
        status_code: int,
        req_headers: dict[str, str] | None = None,
        resp_headers: dict[str, str] | None = None,
        req_body: bytes = b"",
        resp_body: bytes = b"",
    ) -> TrafficRecord:
        assessment_id = _validate_assessment_id(assessment_id)
        if not isinstance(method, str) or not _METHOD_RE.fullmatch(method):
            raise ValueError("method must be a valid HTTP method token")
        method = method.upper()
        url = _validate_url(url)
        if isinstance(status_code, bool) or not isinstance(status_code, int) or not 100 <= status_code <= 599:
            raise ValueError("status_code must be an integer from 100 to 599")
        req_headers = _validate_headers(req_headers, "request headers")
        resp_headers = _validate_headers(resp_headers, "response headers")
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        clean_url = redact_url(url)
        clean_req_h = _redact_headers(req_headers)
        clean_resp_h = _redact_headers(resp_headers)
        clean_req_body = _redact_body(req_body)
        clean_resp_body = _redact_body(resp_body)
        rid = uuid.uuid4().hex
        now = time.time()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO http_traffic (
                    record_id, assessment_id, method, url, host, status_code,
                    req_headers_json, resp_headers_json, req_body_zlib, resp_body_zlib, captured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    assessment_id,
            method,
                    clean_url,
                    host,
                    int(status_code),
                    json.dumps(clean_req_h, sort_keys=True),
                    json.dumps(clean_resp_h, sort_keys=True),
                    zlib.compress(clean_req_body, level=6),
                    zlib.compress(clean_resp_body, level=6),
                    now,
                ),
            )
        rec = TrafficRecord(
            record_id=rid,
            assessment_id=assessment_id,
            method=method,
            url=clean_url,
            host=host,
            status_code=int(status_code),
            req_headers=clean_req_h,
            resp_headers=clean_resp_h,
            req_body=clean_req_body,
            resp_body=clean_resp_body,
            captured_at=now,
        )
        for fn in self._listeners:
            fn(rec)
        return rec

    def get(self, record_id: str) -> TrafficRecord | None:
        """Return one traffic record by durable identifier."""
        if (
            not isinstance(record_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", record_id.strip(), re.IGNORECASE)
        ):
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM http_traffic WHERE record_id = ?",
                (record_id.strip(),),
            ).fetchone()
        if row is None:
            return None
        return TrafficRecord(
            record_id=row["record_id"],
            assessment_id=row["assessment_id"],
            method=row["method"],
            url=row["url"],
            host=row["host"],
            status_code=int(row["status_code"]),
            req_headers=json.loads(row["req_headers_json"]),
            resp_headers=json.loads(row["resp_headers_json"]),
            req_body=zlib.decompress(row["req_body_zlib"]),
            resp_body=zlib.decompress(row["resp_body_zlib"]),
            captured_at=float(row["captured_at"]),
            archived_at=float(row["archived_at"]) if row["archived_at"] is not None else None,
        )

    def search(
        self,
        *,
        assessment_id: str | None = None,
        host: str | None = None,
        method: str | None = None,
        status_code: int | None = None,
        url_contains: str | None = None,
        limit: int = 100,
        include_archived: bool = False,
    ) -> list[TrafficRecord]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer from 1 to 1000")
        if not isinstance(include_archived, bool):
            raise TypeError("include_archived must be a boolean")
        clauses: list[str] = []
        params: list[Any] = []
        if assessment_id is not None:
            clauses.append("assessment_id = ?")
            params.append(_validate_assessment_id(assessment_id))
        if host:
            if (
                not isinstance(host, str)
                or not host.strip()
                or len(host) > 253
                or any(ord(char) < 33 or ord(char) == 127 for char in host)
            ):
                raise ValueError("host must be printable text")
            clauses.append("host = ?")
            params.append(host.strip().lower())
        if method:
            if not isinstance(method, str) or not _METHOD_RE.fullmatch(method):
                raise ValueError("method must be a valid HTTP method token")
            clauses.append("method = ?")
            params.append(method.strip().upper())
        if status_code is not None:
            if isinstance(status_code, bool) or not isinstance(status_code, int) or not 100 <= status_code <= 599:
                raise ValueError("status_code must be an integer from 100 to 599")
            clauses.append("status_code = ?")
            params.append(int(status_code))
        if url_contains:
            if (
                not isinstance(url_contains, str)
                or len(url_contains) > 1024
                or any(ord(char) < 32 or ord(char) == 127 for char in url_contains)
            ):
                raise ValueError("url_contains must be printable text")
            clauses.append("url LIKE ?")
            params.append(f"%{url_contains}%")
        if not include_archived:
            clauses.append("archived_at IS NULL")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM http_traffic {where} ORDER BY captured_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [
            TrafficRecord(
                record_id=r["record_id"],
                assessment_id=r["assessment_id"],
                method=r["method"],
                url=r["url"],
                host=r["host"],
                status_code=int(r["status_code"]),
                req_headers=json.loads(r["req_headers_json"]),
                resp_headers=json.loads(r["resp_headers_json"]),
                req_body=zlib.decompress(r["req_body_zlib"]),
                resp_body=zlib.decompress(r["resp_body_zlib"]),
                captured_at=float(r["captured_at"]),
                archived_at=float(r["archived_at"]) if r["archived_at"] is not None else None,
            )
            for r in rows
        ]

    def archive(
        self,
        *,
        assessment_id: str,
        before: float | None = None,
    ) -> int:
        """Mark captured traffic archived without deleting its evidence (A101/A104)."""
        assessment_id = _validate_assessment_id(assessment_id)
        if before is not None and (
            isinstance(before, bool) or not isinstance(before, (int, float)) or before < 0
        ):
            raise ValueError("before must be a non-negative timestamp")
        archived_at = time.time()
        with self._connect() as conn:
            if before is None:
                cursor = conn.execute(
                    "UPDATE http_traffic SET archived_at = ? "
                    "WHERE assessment_id = ? AND archived_at IS NULL",
                    (archived_at, assessment_id),
                )
            else:
                cursor = conn.execute(
                    "UPDATE http_traffic SET archived_at = ? "
                    "WHERE assessment_id = ? AND archived_at IS NULL AND captured_at < ?",
                    (archived_at, assessment_id, float(before)),
                )
            return int(cursor.rowcount)
