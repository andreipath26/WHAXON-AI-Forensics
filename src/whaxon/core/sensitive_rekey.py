"""Transactional re-encryption of classified JobStore columns under a new key."""
from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import subprocess
import time
from pathlib import Path

from .sensitive_vault import SensitiveEvidenceVault, SensitiveVaultError
from .store import _ENCRYPTED_COLUMN_PREFIX, _SENSITIVE_COLUMNS, _SENSITIVE_PRIMARY_KEYS, JobStore


def rotate_sensitive_database_key(
    database_path: str | Path, old_key_file: str | Path, new_key_file: str | Path
) -> dict[str, int | str]:
    """Re-encrypt every classified database cell and atomically switch key state.

    The caller must stop WHAXON services and workers first. The row updates and
    key-state change share one EXCLUSIVE transaction. A durable pending-VACUUM
    marker ensures startup can finish secure page/WAL cleanup after interruption.
    """
    db_path = Path(database_path).absolute()
    try:
        info = db_path.lstat()
    except OSError as exc:
        raise SensitiveVaultError(f"Cannot access JobStore database: {exc}") from exc
    if (
        stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid() or info.st_nlink != 1
        or stat.S_IMODE(info.st_mode) & 0o022
    ):
        raise SensitiveVaultError(
            "JobStore database must be a service-owned regular file with no unsafe write permissions"
        )

    vault_root = db_path.parent / "sensitive-evidence"
    old_vault = SensitiveEvidenceVault(vault_root, old_key_file)
    new_vault = SensitiveEvidenceVault(vault_root, new_key_file)
    if old_vault.key_id == new_vault.key_id:
        raise SensitiveVaultError("New vault key is identical to the current key")

    connection = sqlite3.connect(db_path, timeout=60.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    migrated = 0
    try:
        connection.execute("PRAGMA secure_delete=ON")
        connection.execute("BEGIN EXCLUSIVE")
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "sensitive_column_key_state" not in tables or "sensitive_column_migrations" not in tables:
            raise SensitiveVaultError("Sensitive-column encryption is not initialized for this database")
        state = connection.execute(
            "SELECT key_id, envelope_version FROM sensitive_column_key_state WHERE singleton=1"
        ).fetchone()
        if state is None or state["key_id"] != old_vault.key_id:
            raise SensitiveVaultError("The supplied old key does not match the database key state")
        if state["envelope_version"] != 1:
            raise SensitiveVaultError("Unsupported sensitive database envelope version")
        marker = connection.execute(
            "SELECT key_id FROM sensitive_column_migrations WHERE migration_id='a230-field-encryption-v1'"
        ).fetchone()
        if marker is None or marker["key_id"] != old_vault.key_id:
            raise SensitiveVaultError("Sensitive-column migration state does not match the old key")

        for table, columns in _SENSITIVE_COLUMNS.items():
            if table not in tables:
                continue
            pk = _SENSITIVE_PRIMARY_KEYS[table]
            present = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            if not set(pk).issubset(present):
                raise SensitiveVaultError(f"Cannot rotate classified table without its primary key: {table}")
            for column in columns:
                if column not in present:
                    continue
                names = ", ".join((*pk, column))
                rows = connection.execute(
                    f"SELECT {names} FROM {table} WHERE {column} IS NOT NULL AND {column} != ''"
                ).fetchall()
                for row in rows:
                    value = row[column]
                    if not isinstance(value, str) or not value.startswith(_ENCRYPTED_COLUMN_PREFIX):
                        raise SensitiveVaultError(
                            f"Plaintext classified value found in {table}.{column}; run the legacy migration first"
                        )
                    identity_values = {key: row[key] for key in pk}
                    row_id = JobStore._row_identity(table, identity_values)
                    plaintext = old_vault.open_column(
                        value, table=table, column=column, row_id=row_id
                    )
                    if table == "assessment_execution_bindings" and column == "job_id":
                        connection.execute(
                            "UPDATE assessment_execution_bindings SET job_lookup_key=? WHERE binding_id=?",
                            (new_vault.lookup_token(
                                "assessment_execution_bindings:job_id", plaintext,
                            ), identity_values["binding_id"]),
                        )
                    elif table == "assessment_execution_bindings" and column == "assessment_id":
                        connection.execute(
                            "UPDATE assessment_execution_bindings SET assessment_lookup_key=? WHERE binding_id=?",
                            (new_vault.lookup_token(
                                "assessment_execution_bindings:assessment_id", plaintext,
                            ), identity_values["binding_id"]),
                        )
                    elif table == "assessment_source_bindings" and column == "job_id":
                        connection.execute(
                            "UPDATE assessment_source_bindings SET job_lookup_key=? WHERE binding_id=?",
                            (new_vault.lookup_token(
                                "assessment_source_bindings:job_id", plaintext,
                            ), identity_values["binding_id"]),
                        )
                    replacement = new_vault.seal_column(
                        plaintext, table=table, column=column, row_id=row_id
                    )
                    where = " AND ".join(f"{key}=?" for key in pk)
                    connection.execute(
                        f"UPDATE {table} SET {column}=? WHERE {where}",
                        (replacement, *(identity_values[key] for key in pk)),
                    )
                    migrated += 1

        now = time.time()
        connection.execute(
            "UPDATE sensitive_column_key_state SET key_id=?, envelope_version=1, updated_at=? WHERE singleton=1",
            (new_vault.key_id, now),
        )
        connection.execute(
            "UPDATE sensitive_column_migrations SET key_id=?, row_count=?, vacuumed_at=NULL "
            "WHERE migration_id='a230-field-encryption-v1'",
            (new_vault.key_id, migrated, ),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()

    # Vacuum only after the atomic key transition commits. If this phase fails,
    # startup sees vacuumed_at=NULL and retries the secure cleanup.
    maintenance = sqlite3.connect(db_path, timeout=60.0, isolation_level=None)
    try:
        maintenance.execute("PRAGMA secure_delete=ON")
        maintenance.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        maintenance.execute("VACUUM")
        maintenance.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        maintenance.execute(
            "UPDATE sensitive_column_migrations SET vacuumed_at=? "
            "WHERE migration_id='a230-field-encryption-v1' AND key_id=?",
            (time.time(), new_vault.key_id),
        )
        maintenance.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        maintenance.close()
    return {"cells_reencrypted": migrated, "old_key_id": old_vault.key_id, "new_key_id": new_vault.key_id}


def rotate_sensitive_key(database_path: str | Path, old_key_file: str | Path, new_key_file: str | Path) -> dict[str, int | str]:
    """Rotate the database and all referenced evidence artifacts; safe to resume."""
    db_path = Path(database_path).absolute()
    # Prevent a live service or worker from writing with a cached old key
    # after the database transaction has switched to the new key.
    if Path("/run/systemd/system").is_dir():
        systemctl = shutil.which("systemctl")
        if not systemctl:
            raise SensitiveVaultError("cannot verify service state before key rotation")
        for unit in ("whaxon.service", "whaxon-workflow-worker.service"):
            check = subprocess.run(
                [systemctl, "is-active", "--quiet", unit],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
            )
            if check.returncode == 0:
                raise SensitiveVaultError(f"stop {unit} before key rotation")
            if check.returncode not in (3, 4):
                raise SensitiveVaultError(f"could not verify that {unit} is stopped")
    old_vault = SensitiveEvidenceVault(db_path.parent / "sensitive-evidence", old_key_file)
    new_vault = SensitiveEvidenceVault(db_path.parent / "sensitive-evidence", new_key_file)
    probe = sqlite3.connect(db_path, timeout=30.0)
    try:
        try:
            row = probe.execute(
                "SELECT key_id FROM sensitive_column_key_state WHERE singleton=1"
            ).fetchone()
        except sqlite3.Error as exc:
            raise SensitiveVaultError("sensitive database key state is unavailable") from exc
    finally:
        probe.close()
    if row is None:
        raise SensitiveVaultError("sensitive database encryption is not initialized")
    if row[0] == old_vault.key_id:
        database_result = rotate_sensitive_database_key(db_path, old_key_file, new_key_file)
    elif row[0] == new_vault.key_id:
        # Resume after a crash between database commit and artifact completion.
        previous = os.environ.get("WHAXON_SENSITIVE_VAULT_KEY_FILE")
        os.environ["WHAXON_SENSITIVE_VAULT_KEY_FILE"] = str(Path(new_key_file).absolute())
        try:
            JobStore(db_path)  # completes any durable pending VACUUM marker
        finally:
            if previous is None:
                os.environ.pop("WHAXON_SENSITIVE_VAULT_KEY_FILE", None)
            else:
                os.environ["WHAXON_SENSITIVE_VAULT_KEY_FILE"] = previous
        database_result = {"cells_reencrypted": 0, "old_key_id": old_vault.key_id, "new_key_id": new_vault.key_id}
    else:
        raise SensitiveVaultError("database is encrypted under neither supplied rotation key")
    from .sensitive_artifact_rekey import rotate_sensitive_artifacts
    artifacts_result = rotate_sensitive_artifacts(db_path, old_key_file, new_key_file)
    return {**database_result, **artifacts_result}
