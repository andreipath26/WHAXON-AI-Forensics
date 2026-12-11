"""Deterministic, transactional SQLite schema migrations.

Migrations are ordered SQL scripts. Their checksum binds the registered
version, name, and exact UTF-8 SQL text, so editing an already-applied
migration fails closed instead of silently changing upgrade history.

The runner accepts a caller-owned :class:`sqlite3.Connection`. It never
closes that connection. If the caller already has a transaction open, the
entire migration batch runs in a savepoint and does not commit the caller's
transaction.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from collections.abc import Iterable

_REGISTRY = "whaxon_schema_migrations"
_SAVEPOINT = "whaxon_schema_migration_batch"
_CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")
_TRANSACTION_CONTROL_RE = re.compile(
    r"^(?:BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b", re.IGNORECASE,
)


class MigrationError(RuntimeError):
    """Base error for invalid or unsafe migration histories."""


class MigrationDriftError(MigrationError):
    """The supplied migration history disagrees with the applied registry."""


@dataclass(frozen=True)
class Migration:
    """One numbered migration represented by a stable SQL script."""

    version: int
    name: str
    sql: str

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version < 1:
            raise ValueError("migration version must be a positive integer")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("migration name is required")
        if not isinstance(self.sql, str) or not self.sql.strip():
            raise ValueError("migration SQL is required")

    @property
    def checksum(self) -> str:
        """Return a stable SHA-256 binding the migration identity and SQL."""
        payload = f"{self.version}\0{self.name}\0{self.sql}".encode()
        return hashlib.sha256(payload).hexdigest()


def _validate_migrations(migrations: Iterable[Migration]) -> tuple[Migration, ...]:
    result = tuple(migrations)
    if any(not isinstance(item, Migration) for item in result):
        raise TypeError("migrations must contain only Migration values")
    if [item.version for item in result] != list(range(1, len(result) + 1)):
        raise ValueError("migration versions must be unique, ordered, and contiguous from 1")
    if len({item.name for item in result}) != len(result):
        raise ValueError("migration names must be unique")
    if any(not _split_statements(item.sql) for item in result):
        raise ValueError("migration SQL must contain at least one statement")
    return result


def _split_statements(script: str) -> tuple[str, ...]:
    """Split SQLite SQL without breaking quoted text, comments, or triggers."""
    statements: list[str] = []
    pending: list[str] = []
    for character in script:
        pending.append(character)
        if character == ";":
            candidate = "".join(pending)
            if not sqlite3.complete_statement(candidate):
                continue
            statement = candidate.strip()
            if _skip_leading_comments(statement).strip():
                statements.append(statement)
            pending.clear()

    remainder = "".join(pending).strip()
    if remainder:
        if not _skip_leading_comments(remainder).strip():
            return tuple(statements)
        candidate = remainder + ";"
        if not sqlite3.complete_statement(candidate):
            raise MigrationError("migration contains an incomplete SQL statement")
        if _skip_leading_comments(candidate).strip():
            statements.append(candidate.strip())
    return tuple(statements)


def _execute_sql_script(connection: sqlite3.Connection, script: str) -> None:
    for statement in _split_statements(script):
        if _TRANSACTION_CONTROL_RE.match(_skip_leading_comments(statement)):
            raise MigrationError(
                "migration scripts must not control the surrounding transaction"
            )
        connection.execute(statement)


def _skip_leading_comments(statement: str) -> str:
    """Return SQL after leading whitespace and SQLite line/block comments."""
    cursor = 0
    while cursor < len(statement):
        while cursor < len(statement) and statement[cursor].isspace():
            cursor += 1
        if statement.startswith("--", cursor):
            newline = statement.find("\n", cursor + 2)
            if newline < 0:
                return ""
            cursor = newline + 1
            continue
        if statement.startswith("/*", cursor):
            end = statement.find("*/", cursor + 2)
            if end < 0:
                return ""
            cursor = end + 2
            continue
        break
    return statement[cursor:]


def _ensure_registry(connection: sqlite3.Connection) -> None:
    connection.execute(
        f"CREATE TABLE IF NOT EXISTS {_REGISTRY} ("
        "version INTEGER PRIMARY KEY CHECK(version > 0), "
        "name TEXT NOT NULL CHECK(length(trim(name)) > 0), "
        "checksum TEXT NOT NULL CHECK(length(checksum) = 64)"
        ")"
    )
    columns = tuple(
        row[1] for row in connection.execute(f"PRAGMA table_info({_REGISTRY})")
    )
    if columns != ("version", "name", "checksum"):
        raise MigrationError("migration registry has an incompatible schema")


def _verify_applied(
    connection: sqlite3.Connection, migrations: tuple[Migration, ...],
) -> int:
    rows = connection.execute(
        f"SELECT version, name, checksum FROM {_REGISTRY} ORDER BY version"
    ).fetchall()
    if len(rows) > len(migrations):
        raise MigrationDriftError(
            "database contains migration versions absent from the supplied history"
        )
    for expected, row in zip(migrations, rows, strict=False):
        version, name, checksum = row
        if version != expected.version:
            raise MigrationDriftError(
                "applied migration history is not a contiguous prefix"
            )
        if name != expected.name:
            raise MigrationDriftError(
                f"migration {version} name differs from the applied registry"
            )
        if not isinstance(checksum, str) or not _CHECKSUM_RE.fullmatch(checksum):
            raise MigrationDriftError(
                f"migration {version} has an invalid registry checksum"
            )
        if checksum != expected.checksum:
            raise MigrationDriftError(
                f"migration {version} checksum differs from the applied registry"
            )
    return len(rows)


def apply_migrations(
    connection: sqlite3.Connection, migrations: Iterable[Migration],
) -> int:
    """Apply pending migrations atomically and return the resulting version.

    The full batch is atomic. On failure, newly-created schema/data and
    registry rows roll back together. The supplied connection remains open.
    """
    if not isinstance(connection, sqlite3.Connection):
        raise TypeError("connection must be a sqlite3.Connection")
    ordered = _validate_migrations(migrations)

    owns_transaction = not connection.in_transaction
    if owns_transaction:
        connection.execute("BEGIN IMMEDIATE")
    else:
        connection.execute(f"SAVEPOINT {_SAVEPOINT}")

    try:
        _ensure_registry(connection)
        applied = _verify_applied(connection, ordered)
        for migration in ordered[applied:]:
            _execute_sql_script(connection, migration.sql)
            connection.execute(
                f"INSERT INTO {_REGISTRY} (version, name, checksum) VALUES (?, ?, ?)",
                (migration.version, migration.name, migration.checksum),
            )
        latest = ordered[-1].version if ordered else 0
        if owns_transaction:
            connection.commit()
        else:
            connection.execute(f"RELEASE SAVEPOINT {_SAVEPOINT}")
        return latest
    except Exception:
        if owns_transaction:
            if connection.in_transaction:
                connection.rollback()
        elif connection.in_transaction:
            connection.execute(f"ROLLBACK TO SAVEPOINT {_SAVEPOINT}")
            connection.execute(f"RELEASE SAVEPOINT {_SAVEPOINT}")
        raise

