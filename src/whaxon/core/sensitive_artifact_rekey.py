"""Resumable authenticated rotation for sensitive evidence artifact files."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .sensitive_vault import (
    _MAGIC,
    _VERSION,
    SensitiveEvidenceVault,
    SensitiveVaultError,
    _canonical_json,
)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            h.update(block)
    finally:
        os.close(fd)
    return h.hexdigest()


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace_refs(value, artifact_id, old, new):
    changed = False
    if isinstance(value, dict):
        if value.get("artifact_id") == artifact_id:
            for field in ("envelope_sha256", "ciphertext_sha256", "key_id"):
                if value.get(field) == old.get(field):
                    value[field] = new[field]
                    changed = True
        for key, child in list(value.items()):
            value[key], did_change = _replace_refs(child, artifact_id, old, new)
            changed |= did_change
    elif isinstance(value, list):
        result = []
        for child in value:
            item, did_change = _replace_refs(child, artifact_id, old, new)
            result.append(item)
            changed |= did_change
        return result, changed
    elif isinstance(value, str) and artifact_id in value:
        for field in ("envelope_sha256", "ciphertext_sha256", "key_id"):
            before = old.get(field)
            if before and before in value:
                value = value.replace(before, new[field])
                changed = True
    return value, changed


def _commit_refs(db_path, new_key_file, row):
    previous = os.environ.get("WHAXON_SENSITIVE_VAULT_KEY_FILE")
    os.environ["WHAXON_SENSITIVE_VAULT_KEY_FILE"] = str(new_key_file)
    try:
        from .store import JobStore, _workflow_evidence_digest
        store = JobStore(db_path)
        c = store._conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            old = {"envelope_sha256": row["old_digest"], "ciphertext_sha256": row["old_cipher"], "key_id": row["old_key"]}
            new = {"envelope_sha256": row["new_digest"], "ciphertext_sha256": row["new_cipher"], "key_id": row["new_key"]}
            evidence = c.execute(
                "SELECT job_id, seq, path, note FROM evidence "
                "WHERE kind IN ('sensitive_evidence','sensitive_credential_material')"
            ).fetchall()
            for item in evidence:
                if item["path"] != row["path"]:
                    continue
                note = item["note"] or ""
                try:
                    parsed = json.loads(note)
                    parsed, changed = _replace_refs(parsed, row["artifact_id"], old, new)
                    updated = json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                except (TypeError, ValueError):
                    updated = note
                    if row["artifact_id"] in note:
                        for field in ("envelope_sha256", "ciphertext_sha256", "key_id"):
                            before = old[field]
                            updated = re.sub(r"(?<=\b" + field + r"=)" + re.escape(before) + r"(?=;|$)", new[field], updated)
                    changed = updated != note
                if changed:
                    c.execute("UPDATE evidence SET note=? WHERE job_id=? AND seq=?", (updated, item["job_id"], item["seq"]))

            c.execute(
                "UPDATE workflow_partial_evidence_seals SET envelope_sha256=? "
                "WHERE artifact_id=? AND envelope_sha256=?",
                (row["new_digest"], row["artifact_id"], row["old_digest"]),
            )

            # Hashcat persists the artifact reference in the sealed attempt
            # result as well as the evidence row. Keep that live reference in
            # sync; immutable job-output lines remain historical and are
            # linked by the rotation event below.
            attempt_rows = c.execute(
                "SELECT id, result_json FROM task_attempts WHERE id=?",
                (row["context"]["attempt_id"],),
            ).fetchall()
            old_meta = {
                "envelope_sha256": row["old_digest"],
                "ciphertext_sha256": row["old_cipher"],
                "key_id": row["old_key"],
            }
            new_meta = {
                "envelope_sha256": row["new_digest"],
                "ciphertext_sha256": row["new_cipher"],
                "key_id": row["new_key"],
            }
            for attempt_row in attempt_rows:
                text_value = attempt_row["result_json"]
                if not isinstance(text_value, str) or row["artifact_id"] not in text_value:
                    continue
                try:
                    parsed = json.loads(text_value)
                    parsed, changed = _replace_refs(parsed, row["artifact_id"], old_meta, new_meta)
                    updated = json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                except (TypeError, ValueError):
                    updated, changed = text_value, False
                if changed:
                    c.execute(
                        "UPDATE task_attempts SET result_json=? WHERE id=?",
                        (updated, attempt_row["id"]),
                    )
            ctx = row["context"]
            attempt_meta = c.execute(
                "SELECT t.capability_id, p.digest FROM task_attempts a "
                "JOIN workflow_tasks t ON t.id=a.task_id "
                "JOIN workflow_plans p ON p.id=t.plan_id WHERE a.id=? AND p.id=?",
                (ctx["attempt_id"], ctx["plan_id"]),
            ).fetchone()
            prior_seal = c.execute(
                "SELECT digest FROM engine_v2_provider_result_seals WHERE attempt_id=?", (ctx["attempt_id"],)
            ).fetchone()
            new_seal = None
            if prior_seal and attempt_meta:
                new_seal = _workflow_evidence_digest(
                    c, attempt_id=ctx["attempt_id"], job_id=ctx["job_id"], target=ctx["target"],
                    capability_id=attempt_meta["capability_id"], plan_digest=attempt_meta["digest"],
                )
                if new_seal is None:
                    raise SensitiveVaultError("cannot recompute result seal after artifact rotation")
                c.execute("UPDATE engine_v2_provider_result_seals SET digest=? WHERE attempt_id=?", (new_seal, ctx["attempt_id"]))

            if attempt_meta:
                rotation_id = hashlib.sha256((row["artifact_id"] + row["new_digest"]).encode("ascii")).hexdigest()
                found = False
                for event in c.execute(
                    "SELECT detail_json FROM workflow_events WHERE plan_id=? AND event_type='sensitive_artifact_key_rotated'",
                    (ctx["plan_id"],),
                ).fetchall():
                    try:
                        if json.loads(event["detail_json"]).get("rotation_id") == rotation_id:
                            found = True
                            break
                    except (TypeError, ValueError, AttributeError):
                        pass
                if not found:
                    detail = {
                        "rotation_id": rotation_id, "artifact_id": row["artifact_id"],
                        "old_envelope_sha256": row["old_digest"], "new_envelope_sha256": row["new_digest"],
                        "old_ciphertext_sha256": row["old_cipher"], "new_ciphertext_sha256": row["new_cipher"],
                        "old_key_id": row["old_key"], "new_key_id": row["new_key"],
                        "context_sha256": row["context_sha"],
                        "previous_result_seal_sha256": prior_seal["digest"] if prior_seal else None,
                        "current_result_seal_sha256": new_seal,
                    }
                    c.execute(
                        "INSERT INTO workflow_events (plan_id, attempt_id, task_ref, event_type, detail_json, at) "
                        "VALUES (?, ?, ?, 'sensitive_artifact_key_rotated', ?, ?)",
                        (ctx["plan_id"], ctx["attempt_id"], ctx.get("task_id"),
                         json.dumps(detail, sort_keys=True, separators=(",", ":"), ensure_ascii=True), time.time()),
                    )
            c.execute(
                "UPDATE sensitive_artifact_rekey_journal SET state='complete', updated_at=? "
                "WHERE vault_name=? AND artifact_id=?",
                (time.time(), row["vault_name"], row["artifact_id"]),
            )
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()
    finally:
        if previous is None:
            os.environ.pop("WHAXON_SENSITIVE_VAULT_KEY_FILE", None)
        else:
            os.environ["WHAXON_SENSITIVE_VAULT_KEY_FILE"] = previous


def rotate_sensitive_artifacts(database_path, old_key_file, new_key_file, additional_old_key_files=()):
    """Rotate Hydra, secretsdump, and Hashcat artifacts with resumable metadata."""
    db = Path(database_path).absolute()
    old_key_file, new_key_file = Path(old_key_file).absolute(), Path(new_key_file).absolute()
    names = ("sensitive-evidence", "sensitive-artifacts")
    old_vaults = {n: {} for n in names}
    for key_file in (old_key_file, *tuple(additional_old_key_files)):
        for name in names:
            vault = SensitiveEvidenceVault(db.parent / name, key_file)
            old_vaults[name][vault.key_id] = vault
    new_vaults = {n: SensitiveEvidenceVault(db.parent / n, new_key_file) for n in names}
    old_ids = set(old_vaults[names[0]])
    new_id = next(iter(new_vaults.values())).key_id
    if new_id in old_ids:
        raise SensitiveVaultError("new artifact key is identical to an old key")

    raw = sqlite3.connect(db, timeout=30.0)
    try:
        state = raw.execute("SELECT key_id FROM sensitive_column_key_state WHERE singleton=1").fetchone()
        if state is None or state[0] != new_id:
            raise SensitiveVaultError("rotate the database key before artifact keys")
        raw.execute(
            "CREATE TABLE IF NOT EXISTS sensitive_artifact_rekey_journal ("
            "vault_name TEXT NOT NULL, artifact_id TEXT NOT NULL, path TEXT NOT NULL, "
            "old_digest TEXT NOT NULL, new_digest TEXT NOT NULL, old_cipher TEXT NOT NULL, "
            "new_cipher TEXT NOT NULL, old_key TEXT NOT NULL, new_key TEXT NOT NULL, "
            "context_sha TEXT NOT NULL, stage_name TEXT NOT NULL, "
            "state TEXT NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(vault_name,artifact_id))"
        )
        raw.commit()
    finally:
        raw.close()

    count = 0
    for name in names:
        root = db.parent / name
        candidate_vaults, new_vault = old_vaults[name], new_vaults[name]
        probe_vault = next(iter(candidate_vaults.values()), new_vault)
        for path in sorted(root.glob("*.wsv")):
            aid = path.stem
            if not re.fullmatch(r"[0-9a-f]{32}", aid):
                raise SensitiveVaultError("unexpected artifact filename during key rotation")
            jdb = sqlite3.connect(db, timeout=30.0)
            jdb.row_factory = sqlite3.Row
            try:
                rec = jdb.execute(
                    "SELECT * FROM sensitive_artifact_rekey_journal WHERE vault_name=? AND artifact_id=?",
                    (name, aid),
                ).fetchone()
            finally:
                jdb.close()

            if rec is not None and rec["state"] == "complete":
                rec = None
            if rec is not None and rec["new_key"] != new_id:
                raise SensitiveVaultError("resume the pending artifact rotation with its original destination key")

            if rec is None:
                _, header, ref = probe_vault._resolve(path)
                artifact_old_id = header.get("key_id")
                if artifact_old_id == new_id:
                    continue
                old_vault = candidate_vaults.get(artifact_old_id)
                if old_vault is None:
                    raise SensitiveVaultError(
                        f"artifact {aid} uses key {artifact_old_id}; pass that key with --legacy-key"
                    )
                plaintext, context, _ = old_vault._authenticated_plaintext(path, None)
                nonce = secrets.token_bytes(12)
                new_header = {
                    "format_version": _VERSION, "algorithm": "AES-256-GCM", "artifact_id": aid,
                    "key_id": new_id, "context": context, "nonce": nonce.hex(),
                }
                aad = _canonical_json(new_header)
                ciphertext = AESGCM(new_vault._key).encrypt(nonce, plaintext, aad)
                envelope = _MAGIC + len(aad).to_bytes(4, "big") + aad + ciphertext
                fd, stage = tempfile.mkstemp(prefix=f".rekey-{aid}-", dir=root)
                stage_path = Path(stage)
                try:
                    os.fchmod(fd, 0o600)
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(envelope)
                        stream.flush()
                        os.fsync(stream.fileno())
                except Exception:
                    stage_path.unlink(missing_ok=True)
                    raise
                context_json = json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                rec = {
                    "vault_name": name, "artifact_id": aid, "path": str(path),
                    "old_digest": ref["envelope_sha256"], "new_digest": hashlib.sha256(envelope).hexdigest(),
                    "old_cipher": ref["ciphertext_sha256"], "new_cipher": hashlib.sha256(ciphertext).hexdigest(),
                    "old_key": artifact_old_id, "new_key": new_id,
                    "context_sha": hashlib.sha256(context_json.encode("ascii")).hexdigest(),
                    "stage_name": stage_path.name, "state": "prepared",
                }
                jdb = sqlite3.connect(db, timeout=30.0)
                try:
                    jdb.execute("BEGIN IMMEDIATE")
                    jdb.execute(
                        "DELETE FROM sensitive_artifact_rekey_journal "
                        "WHERE vault_name=? AND artifact_id=? AND state='complete'",
                        (name, aid),
                    )
                    jdb.execute(
                        "INSERT INTO sensitive_artifact_rekey_journal VALUES "
                        "(:vault_name,:artifact_id,:path,:old_digest,:new_digest,:old_cipher,:new_cipher,"
                        ":old_key,:new_key,:context_sha,:stage_name,'prepared',:updated)",
                        {**rec, "updated": time.time()},
                    )
                    jdb.commit()
                except Exception:
                    stage_path.unlink(missing_ok=True)
                    raise
                finally:
                    jdb.close()

            rec = dict(rec)
            path = Path(rec["path"])
            stage_path = root / rec["stage_name"]
            digest = _sha(path)
            if digest == rec["old_digest"]:
                if not stage_path.is_file() or stage_path.is_symlink() or _sha(stage_path) != rec["new_digest"]:
                    raise SensitiveVaultError("staged artifact replacement is missing or changed")
                st = stage_path.lstat()
                if st.st_uid != os.geteuid() or st.st_nlink != 1 or (st.st_mode & 0o077):
                    raise SensitiveVaultError("staged artifact replacement permissions are unsafe")
                os.replace(stage_path, path)
                _sync_dir(root)
                digest = _sha(path)
            if digest != rec["new_digest"]:
                raise SensitiveVaultError("artifact matches neither journaled envelope digest")
            _, context, checked = new_vault._authenticated_plaintext(path, None)
            context_json = json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            if hashlib.sha256(context_json.encode("ascii")).hexdigest() != rec["context_sha"] or checked["envelope_sha256"] != rec["new_digest"]:
                raise SensitiveVaultError("new artifact context or digest validation failed")
            rec["context"] = context
            _commit_refs(db, new_key_file, rec)
            stage_path.unlink(missing_ok=True)
            count += 1
    return {"artifacts_rotated_or_resumed": count, "old_key_ids": ",".join(sorted(old_ids)), "new_key_id": new_id}
