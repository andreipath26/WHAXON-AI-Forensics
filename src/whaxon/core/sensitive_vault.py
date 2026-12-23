"""Encrypted, task-bound storage for sensitive forensic evidence.

Key material is operator-managed as a raw 32-byte file referenced by
WHAXON_SENSITIVE_VAULT_KEY_FILE (or passed explicitly). No plaintext key is read
from the environment. Artifacts use AES-256-GCM and are never exposed by HTTP.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_MAGIC = b"WHAXON-SENSITIVE-EVIDENCE\x00"
_VERSION = 1
_CONTEXT_FIELDS = (
    "job_id",
    "plan_id",
    "task_id",
    "attempt_id",
    "target",
    "purpose",
    "provider_id",
    "provider_version",
    "manifest_fingerprint",
)
_ID_RE = re.compile(r"^[0-9a-f]{32}$")


class SensitiveVaultError(RuntimeError):
    """Vault configuration, integrity, or authorization failure."""


def _canonical_json(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


class SensitiveEvidenceVault:
    """Store sensitive evidence as authenticated ciphertext in a private directory."""

    def __init__(self, root_dir: str | Path, key_file: str | Path | None = None):
        self.root_dir = Path(root_dir).absolute()
        configured = key_file or os.environ.get("WHAXON_SENSITIVE_VAULT_KEY_FILE")
        if not configured:
            raise SensitiveVaultError(
                "Set WHAXON_SENSITIVE_VAULT_KEY_FILE to an operator-managed 32-byte key file"
            )
        self.key_file = Path(configured).absolute()
        self._ensure_root()
        self._key = self._read_key()
        self.key_id = hashlib.sha256(b"whaxon-sensitive-vault-key-id-v1\x00" + self._key).hexdigest()[:24]

    def _ensure_root(self) -> None:
        try:
            self.root_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            st = self.root_dir.lstat()
        except OSError as exc:
            raise SensitiveVaultError(f"Cannot prepare sensitive evidence directory: {exc}") from exc
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise SensitiveVaultError("Sensitive evidence root must be a real directory")
        if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
            raise SensitiveVaultError("Sensitive evidence root must be service-owned and mode 0700")
        current = self.root_dir.parent
        while True:
            try:
                parent_stat = current.lstat()
            except OSError as exc:
                raise SensitiveVaultError("Sensitive evidence root has an inaccessible parent") from exc
            if stat.S_ISLNK(parent_stat.st_mode) or not stat.S_ISDIR(parent_stat.st_mode):
                raise SensitiveVaultError("Sensitive evidence root path must not traverse symlinks")
            mode = stat.S_IMODE(parent_stat.st_mode)
            if mode & 0o022 and not (mode & stat.S_ISVTX):
                raise SensitiveVaultError("Sensitive evidence root parent is writable by other users")
            if current.parent == current:
                break
            current = current.parent

    def _read_key(self) -> bytes:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.key_file, flags)
            try:
                st = os.fstat(fd)
                if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                        or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) not in (0o400, 0o600)):
                    raise SensitiveVaultError("Vault key must be a service-owned regular file with mode 0400 or 0600")
                key = os.read(fd, 33)
            finally:
                os.close(fd)
        except OSError as exc:
            raise SensitiveVaultError(f"Cannot read operator-managed vault key file: {exc}") from exc
        if len(key) != 32:
            raise SensitiveVaultError("Vault key file must contain exactly 32 raw bytes")
        return key

    @staticmethod
    def _context(context: Mapping[str, Any]) -> dict[str, str]:
        result: dict[str, str] = {}
        for field in _CONTEXT_FIELDS:
            value = context.get(field)
            if not isinstance(value, str) or not value or len(value) > 1024:
                raise SensitiveVaultError(f"Missing or invalid task context field: {field}")
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
                raise SensitiveVaultError(f"Control characters are not allowed in {field}")
            result[field] = value
        return result

    def _resolve(self, reference: str | Path | Mapping[str, Any]) -> tuple[bytes, dict[str, Any], dict[str, Any]]:
        if isinstance(reference, Mapping):
            artifact_id = reference.get("artifact_id")
            path = Path(str(reference.get("path", ""))).absolute()
            expected_digest = reference.get("envelope_sha256")
        else:
            path = Path(reference).absolute()
            artifact_id = path.stem
            expected_digest = None
        if not isinstance(artifact_id, str) or not _ID_RE.fullmatch(artifact_id):
            raise SensitiveVaultError("Invalid sensitive evidence artifact ID")
        # Snapshot restoration preserves encrypted metadata, including the
        # source absolute path. Rebase by the immutable artifact ID when the
        # recorded path belongs to the source vault, but never accept an
        # arbitrary outside path.
        canonical_path = self.root_dir / f"{artifact_id}.wsv"
        if path != canonical_path:
            if canonical_path.is_file():
                path = canonical_path
            else:
                raise SensitiveVaultError("Artifact path is outside the configured sensitive evidence root")
        if path.parent != self.root_dir or path.name != f"{artifact_id}.wsv":
            raise SensitiveVaultError("Artifact path is outside the configured sensitive evidence root")
        try:
            st = path.lstat()
        except OSError as exc:
            raise SensitiveVaultError(f"Cannot access sensitive evidence artifact: {exc}") from exc
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.geteuid() or st.st_nlink != 1
                or stat.S_IMODE(st.st_mode) != 0o600):
            raise SensitiveVaultError("Sensitive evidence artifact ownership or permissions are unsafe")
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
            try:
                opened = os.fstat(fd)
                if (not stat.S_ISREG(opened.st_mode) or opened.st_uid != os.geteuid()
                        or opened.st_nlink != 1 or stat.S_IMODE(opened.st_mode) != 0o600
                        or opened.st_dev != st.st_dev or opened.st_ino != st.st_ino):
                    raise SensitiveVaultError("Sensitive evidence artifact changed during secure open")
                chunks = []
                while True:
                    chunk = os.read(fd, 1024 * 1024)
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks)
            finally:
                os.close(fd)
        except OSError as exc:
            raise SensitiveVaultError(f"Cannot securely open sensitive evidence artifact: {exc}") from exc
        envelope_digest = hashlib.sha256(raw).hexdigest()
        if expected_digest is not None and not secrets.compare_digest(str(expected_digest), envelope_digest):
            raise SensitiveVaultError("Sensitive evidence envelope digest mismatch")
        if not raw.startswith(_MAGIC) or len(raw) < len(_MAGIC) + 4:
            raise SensitiveVaultError("Invalid sensitive evidence envelope")
        pos = len(_MAGIC)
        header_size = int.from_bytes(raw[pos:pos + 4], "big")
        pos += 4
        if header_size <= 0 or header_size > 65536 or len(raw) < pos + header_size + 12 + 16:
            raise SensitiveVaultError("Invalid sensitive evidence envelope header")
        try:
            header = json.loads(raw[pos:pos + header_size])
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SensitiveVaultError("Invalid sensitive evidence envelope header") from exc
        if not isinstance(header, dict):
            raise SensitiveVaultError("Invalid sensitive evidence envelope header")
        ciphertext_digest = hashlib.sha256(raw[pos + header_size:]).hexdigest()
        expected_ciphertext = reference.get("ciphertext_sha256") if isinstance(reference, Mapping) else None
        if expected_ciphertext is not None and not secrets.compare_digest(str(expected_ciphertext), ciphertext_digest):
            raise SensitiveVaultError("Sensitive evidence ciphertext digest mismatch")
        return raw, header, {"artifact_id": artifact_id, "path": str(path),
                             "envelope_sha256": envelope_digest, "ciphertext_sha256": ciphertext_digest,
                             "expected_digest": expected_digest}

    def store(
        self,
        data: bytes,
        *,
        job_id: str,
        plan_id: str,
        task_id: str,
        attempt_id: str,
        target: str,
        purpose: str,
        provider_id: str,
        provider_version: str,
        manifest_fingerprint: str,
    ) -> dict[str, Any]:
        """Encrypt bytes and atomically publish a mode-0600 authenticated artifact."""
        if not isinstance(data, bytes):
            raise TypeError("SensitiveEvidenceVault.store accepts bytes only")
        context = self._context(locals())
        artifact_id = secrets.token_hex(16)
        nonce = secrets.token_bytes(12)
        header = {
            "format_version": _VERSION,
            "algorithm": "AES-256-GCM",
            "artifact_id": artifact_id,
            "key_id": self.key_id,
            "context": context,
            "nonce": nonce.hex(),
        }
        aad = _canonical_json(header)
        ciphertext = AESGCM(self._key).encrypt(nonce, data, aad)
        envelope = _MAGIC + len(aad).to_bytes(4, "big") + aad + ciphertext
        target_path = self.root_dir / f"{artifact_id}.wsv"
        temp_name: str | None = None
        try:
            fd, temp_name = tempfile.mkstemp(prefix=".vault-", dir=self.root_dir)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb", closefd=True) as stream:
                stream.write(envelope)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temp_name, target_path, follow_symlinks=False)
            os.unlink(temp_name)
            temp_name = None
            dir_fd = os.open(self.root_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError as exc:
            if temp_name:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
            raise SensitiveVaultError(f"Could not atomically store sensitive evidence: {exc}") from exc
        digest = hashlib.sha256(envelope).hexdigest()
        return {
            "artifact_id": artifact_id,
            "path": str(target_path),
            "ciphertext_sha256": hashlib.sha256(ciphertext).hexdigest(),
            "envelope_sha256": digest,
            "size_bytes": len(envelope),
            "plaintext_size_bytes": len(data),
            "key_id": self.key_id,
            "algorithm": "AES-256-GCM",
            "format_version": _VERSION,
            **context,
        }

    def _authenticated_plaintext(
        self, reference: str | Path | Mapping[str, Any], expected_context: Mapping[str, Any] | None
    ) -> tuple[bytes, dict[str, Any], dict[str, Any]]:
        raw, header, ref = self._resolve(reference)
        if (header.get("format_version") != _VERSION or header.get("algorithm") != "AES-256-GCM"
                or header.get("artifact_id") != ref["artifact_id"]
                or header.get("key_id") != self.key_id):
            raise SensitiveVaultError("Sensitive evidence metadata does not match this vault key or format")
        context = self._context(header.get("context", {}))
        if expected_context is not None:
            for field, value in expected_context.items():
                if field not in context or context[field] != value:
                    raise SensitiveVaultError(f"Sensitive evidence context mismatch: {field}")
        pos = len(_MAGIC)
        header_size = int.from_bytes(raw[pos:pos + 4], "big")
        pos += 4
        aad = raw[pos:pos + header_size]
        try:
            nonce = bytes.fromhex(header["nonce"])
            if len(nonce) != 12:
                raise ValueError("invalid nonce")
            plaintext = AESGCM(self._key).decrypt(nonce, raw[pos + header_size:], aad)
        except Exception as exc:
            raise SensitiveVaultError("Sensitive evidence authentication failed") from exc
        return plaintext, context, ref

    def lookup_token(self, namespace: str, value: str) -> str:
        """Return a keyed, domain-separated blind index for an exact database lookup."""
        if not isinstance(namespace, str) or not namespace or not isinstance(value, str) or not value:
            raise SensitiveVaultError("Sensitive lookup namespace and value are required")
        derived_key = hmac.new(
            self._key, b"whaxon-db-lookup-key-v1", hashlib.sha256,
        ).digest()
        message = _canonical_json({
            "domain": "whaxon-db-lookup-v1",
            "namespace": namespace,
            "value": value,
        })
        return hmac.new(derived_key, message, hashlib.sha256).hexdigest()

    def seal_column(
        self, value: str, *, table: str, column: str, row_id: str | int
    ) -> str:
        """Return a versioned AES-GCM envelope bound to one database cell."""
        if not isinstance(value, str):
            raise TypeError("Sensitive column values must be text")
        if not all(isinstance(part, str) and part for part in (table, column)):
            raise SensitiveVaultError("Sensitive column table and column names are required")
        row_key = str(row_id)
        if not row_key or len(row_key) > 2048:
            raise SensitiveVaultError("Invalid sensitive column row identity")
        context = {"table": table, "column": column, "row_id": row_key}
        nonce = secrets.token_bytes(12)
        header = {
            "format_version": _VERSION,
            "algorithm": "AES-256-GCM",
            "key_id": self.key_id,
            "context": context,
            "nonce": nonce.hex(),
        }
        aad = _canonical_json(header)
        ciphertext = AESGCM(self._key).encrypt(nonce, value.encode("utf-8"), aad)
        envelope = {
            **header,
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        return "whaxon:encrypted-column:" + base64.b64encode(_canonical_json(envelope)).decode("ascii")

    def open_column(
        self, value: str, *, table: str, column: str, row_id: str | int
    ) -> str:
        """Authenticate and decrypt a cell only for its original row and column."""
        prefix = "whaxon:encrypted-column:"
        if not isinstance(value, str) or not value.startswith(prefix):
            raise SensitiveVaultError("Sensitive column is not encrypted")
        try:
            envelope = json.loads(base64.b64decode(value[len(prefix):], validate=True))
            context = envelope["context"]
            nonce = bytes.fromhex(envelope["nonce"])
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise SensitiveVaultError("Invalid sensitive column envelope") from exc
        expected = {"table": table, "column": column, "row_id": str(row_id)}
        if (envelope.get("format_version") != _VERSION
                or envelope.get("algorithm") != "AES-256-GCM"
                or envelope.get("key_id") != self.key_id
                or context != expected
                or len(nonce) != 12):
            raise SensitiveVaultError("Sensitive column context or key mismatch")
        aad = _canonical_json({
            "format_version": _VERSION,
            "algorithm": "AES-256-GCM",
            "key_id": self.key_id,
            "context": expected,
            "nonce": nonce.hex(),
        })
        try:
            return AESGCM(self._key).decrypt(nonce, ciphertext, aad).decode("utf-8")
        except Exception as exc:
            raise SensitiveVaultError("Sensitive column authentication failed") from exc

    def verify(
        self, reference: str | Path | Mapping[str, Any], *, expected_context: Mapping[str, Any] | None = None
    ) -> bool:
        """Authenticate the artifact and discard plaintext in process memory."""
        plaintext, _, _ = self._authenticated_plaintext(reference, expected_context)
        # Python bytes cannot be reliably zeroized; do not persist or return this value.
        del plaintext
        return True

    def decrypt(
        self,
        reference: str | Path | Mapping[str, Any],
        *,
        expected_context: Mapping[str, Any],
        actor: str,
        audit_callback: Callable[[dict[str, Any]], None],
    ) -> bytes:
        """Return authenticated plaintext only after a mandatory local audit callback."""
        if not isinstance(actor, str) or not actor.strip():
            raise SensitiveVaultError("A nonempty actor identity is required for decryption")
        if not callable(audit_callback):
            raise SensitiveVaultError("An audit callback is required for decryption")
        plaintext, context, ref = self._authenticated_plaintext(reference, expected_context)
        audit_callback({
            "action": "sensitive_evidence.decrypt",
            "actor": actor,
            "artifact_id": ref["artifact_id"],
            "envelope_sha256": ref["envelope_sha256"],
            "job_id": context["job_id"],
            "task_id": context["task_id"],
            "target": context["target"],
            "purpose": context["purpose"],
        })
        return plaintext
