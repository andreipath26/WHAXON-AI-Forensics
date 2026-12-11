import sqlite3

import pytest

from whaxon.core.schema_migrations import (
    Migration,
    MigrationDriftError,
    MigrationError,
    apply_migrations,
)


def test_fresh_database_applies_numbered_migrations_and_records_checksums():
    connection = sqlite3.connect(":memory:")
    migrations = (
        Migration(1, "create records", "CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT);"),
        Migration(2, "seed first record", "INSERT INTO records(value) VALUES ('first');"),
    )

    assert apply_migrations(connection, migrations) == 2
    assert connection.execute("SELECT id, value FROM records").fetchall() == [(1, "first")]
    assert connection.execute(
        "SELECT version, name, checksum FROM whaxon_schema_migrations ORDER BY version"
    ).fetchall() == [
        (migration.version, migration.name, migration.checksum)
        for migration in migrations
    ]


def test_reapplying_same_history_is_idempotent():
    connection = sqlite3.connect(":memory:")
    migrations = (
        Migration(1, "create records", "CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT);"),
        Migration(2, "seed first record", "INSERT INTO records(value) VALUES ('first');"),
    )

    assert apply_migrations(connection, migrations) == 2
    assert apply_migrations(connection, migrations) == 2
    assert connection.execute("SELECT value FROM records").fetchall() == [("first",)]
    assert connection.execute(
        "SELECT COUNT(*) FROM whaxon_schema_migrations"
    ).fetchone() == (2,)


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        (
            (Migration(1, "renamed migration", "CREATE TABLE records(id INTEGER);"),),
            "name differs",
        ),
        (
            (Migration(1, "create records", "CREATE TABLE records(id TEXT);"),),
            "checksum differs",
        ),
    ],
)
def test_applied_name_or_checksum_mismatch_fails_closed(changed, message):
    connection = sqlite3.connect(":memory:")
    original = Migration(1, "create records", "CREATE TABLE records(id INTEGER);")
    apply_migrations(connection, (original,))

    with pytest.raises(MigrationDriftError, match=message):
        apply_migrations(connection, changed)

    assert connection.execute(
        "SELECT version, name, checksum FROM whaxon_schema_migrations"
    ).fetchone() == (1, original.name, original.checksum)


def test_failure_rolls_back_whole_batch_and_registry_rows():
    connection = sqlite3.connect(":memory:")
    migrations = (
        Migration(1, "create records", "CREATE TABLE records(id INTEGER PRIMARY KEY);"),
        Migration(
            2,
            "failing change",
            "CREATE TABLE transient(id INTEGER); INSERT INTO missing_table VALUES (1);",
        ),
    )

    with pytest.raises(sqlite3.OperationalError, match="missing_table"):
        apply_migrations(connection, migrations)

    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "records" not in tables
    assert "transient" not in tables
    assert "whaxon_schema_migrations" not in tables


def test_existing_database_data_survives_additive_migration():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE legacy_records(id INTEGER PRIMARY KEY, value TEXT)")
    connection.execute("INSERT INTO legacy_records(value) VALUES ('preserve me')")
    connection.commit()
    migrations = (
        Migration(
            1,
            "add optional status",
            "ALTER TABLE legacy_records ADD COLUMN status TEXT NOT NULL DEFAULT 'active';",
        ),
        Migration(
            2,
            "create record index",
            "CREATE INDEX idx_legacy_records_status ON legacy_records(status);",
        ),
    )

    assert apply_migrations(connection, migrations) == 2
    assert connection.execute(
        "SELECT id, value, status FROM legacy_records"
    ).fetchall() == [(1, "preserve me", "active")]


def test_caller_transaction_is_not_committed_by_runner():
    connection = sqlite3.connect(":memory:")
    connection.execute("BEGIN")
    connection.execute("CREATE TABLE caller_work(value TEXT)")
    connection.execute("INSERT INTO caller_work VALUES ('pending')")
    migrations = (Migration(1, "create records", "CREATE TABLE records(id INTEGER);"),)

    assert apply_migrations(connection, migrations) == 1
    assert connection.in_transaction
    connection.rollback()

    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "caller_work" not in tables
    assert "records" not in tables
    assert "whaxon_schema_migrations" not in tables


def test_failed_migration_rolls_back_savepoint_without_rolling_back_caller_work():
    connection = sqlite3.connect(":memory:")
    connection.execute("BEGIN")
    connection.execute("CREATE TABLE caller_work(value TEXT)")
    connection.execute("INSERT INTO caller_work VALUES ('keep')")
    migrations = (
        Migration(1, "create records", "CREATE TABLE records(id INTEGER);"),
        Migration(2, "fail", "INSERT INTO missing_table VALUES (1);"),
    )

    with pytest.raises(sqlite3.OperationalError, match="missing_table"):
        apply_migrations(connection, migrations)

    assert connection.in_transaction
    assert connection.execute("SELECT value FROM caller_work").fetchall() == [("keep",)]
    connection.commit()
    assert connection.execute("SELECT value FROM caller_work").fetchall() == [("keep",)]
    assert connection.execute(
        "SELECT name FROM sqlite_master WHERE name='records'"
    ).fetchone() is None


def test_runner_rejects_migration_transaction_control():
    connection = sqlite3.connect(":memory:")
    migrations = (Migration(1, "unsafe", "CREATE TABLE records(id INTEGER); COMMIT;"),)

    with pytest.raises(MigrationError, match="transaction"):
        apply_migrations(connection, migrations)

