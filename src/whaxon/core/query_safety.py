"""Safe query shape validation and sensitive-field key rotation plans (A273)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_FORBIDDEN_SQL_RE = re.compile(
    r"(?i)\b(?:attach\s+database|load_extension|pragma\s+writable_schema|drop\s+table)\b"
)


class QuerySafetyError(ValueError):
    """Raised when a SQL query shape violates parameterization or safety policy."""


def validate_safe_query_shape(sql: str, params: tuple[object, ...] | dict[str, object] = ()) -> str:
    """Ensure SQL is single-statement, parameterized, and free of dangerous pragmas/DDL."""
    if not isinstance(sql, str) or not sql.strip():
        raise QuerySafetyError("SQL statement must be non-empty")
    stripped = sql.strip()
    # Reject multi-statement queries (semicolons other than an optional trailing semicolon)
    body = stripped[:-1] if stripped.endswith(";") else stripped
    if ";" in body:
        raise QuerySafetyError("multi-statement SQL is forbidden")
    if _FORBIDDEN_SQL_RE.search(body):
        raise QuerySafetyError("forbidden SQL directive detected")
    if params:
        has_positional = "?" in body
        has_named = bool(re.search(r":[A-Za-z_][A-Za-z0-9_]*", body))
        if isinstance(params, dict) and not has_named:
            raise QuerySafetyError("dict params require named :param placeholders")
        if isinstance(params, tuple) and not has_positional:
            raise QuerySafetyError("tuple params require positional ? placeholders")
    return stripped


@dataclass
class KeyRotationPlan:
    """Tracks sensitive-field key rotation across active and retired key versions."""

    active_key_id: str
    retired_key_ids: list[str] = field(default_factory=list)
    records_rekeyed: int = 0
    records_remaining: int = 0

    def rotate_to(self, new_key_id: str, *, total_records: int) -> None:
        clean = new_key_id.strip()
        if not clean or clean == self.active_key_id:
            raise ValueError("new_key_id must be distinct and non-empty")
        if self.active_key_id not in self.retired_key_ids:
            self.retired_key_ids.append(self.active_key_id)
        self.active_key_id = clean
        self.records_rekeyed = 0
        self.records_remaining = max(0, total_records)

    def mark_batch_rekeyed(self, count: int) -> None:
        if count < 0:
            raise ValueError("count must be non-negative")
        applied = min(count, self.records_remaining)
        self.records_rekeyed += applied
        self.records_remaining -= applied

    @property
    def complete(self) -> bool:
        return self.records_remaining == 0
