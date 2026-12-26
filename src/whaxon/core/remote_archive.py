"""Encrypted S3-compatible remote archival (A209, A210) and upload verification (A212)."""
from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .archive_bundle import verify_assessment_archive
from .mcp_client import validate_mcp_endpoint

_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_MAGIC = b"WXARC1"


class RemoteArchiveError(ValueError):
    """Raised when encrypted archival or remote upload verification fails."""


def encrypt_archive_bytes(plaintext: bytes, key: bytes, *, assessment_id: str) -> bytes:
    """Encrypt archive bytes with AES-256-GCM bound to assessment_id AAD (A210)."""
    if len(key) != 32:
        raise RemoteArchiveError("archive encryption key must be 32 bytes")
    if not assessment_id:
        raise RemoteArchiveError("assessment_id is required for AAD binding")
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext, assessment_id.encode("utf-8"))
    return _MAGIC + nonce + ct


def decrypt_archive_bytes(blob: bytes, key: bytes, *, assessment_id: str) -> bytes:
    """Decrypt and authenticate an encrypted assessment archive."""
    if len(key) != 32:
        raise RemoteArchiveError("archive encryption key must be 32 bytes")
    if len(blob) < len(_MAGIC) + 12 + 16 or not blob.startswith(_MAGIC):
        raise RemoteArchiveError("invalid encrypted archive header")
    nonce = blob[len(_MAGIC) : len(_MAGIC) + 12]
    ct = blob[len(_MAGIC) + 12 :]
    try:
        return AESGCM(key).decrypt(nonce, ct, assessment_id.encode("utf-8"))
    except Exception as exc:
        raise RemoteArchiveError("encrypted archive authentication failed") from exc


@dataclass(frozen=True)
class S3ArchiveTarget:
    endpoint: str
    bucket: str
    prefix: str = "whaxon-archives"
    allow_loopback_http: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "endpoint",
            validate_mcp_endpoint(
                self.endpoint, allow_loopback_http=self.allow_loopback_http
            ),
        )
        if not _BUCKET_RE.fullmatch(self.bucket):
            raise RemoteArchiveError(f"invalid S3 bucket name: {self.bucket!r}")

    def object_url(self, key_name: str) -> str:
        clean_prefix = self.prefix.strip("/")
        clean_key = key_name.lstrip("/")
        path = f"{clean_prefix}/{clean_key}" if clean_prefix else clean_key
        return f"{self.endpoint}/{self.bucket}/{path}"


@dataclass(frozen=True)
class RemoteArchiveReceipt:
    url: str
    assessment_id: str
    ciphertext_sha256: str
    ciphertext_size: int
    etag: str
    verified: bool


@dataclass
class RemoteArchiveClient:
    """S3-compatible encrypted archive uploader with digest verification (A209, A212)."""

    target: S3ArchiveTarget
    put_object: Callable[[str, dict[str, str], bytes], dict[str, Any]]

    def upload_encrypted_archive(
        self,
        archive_path: str | Path,
        *,
        key: bytes,
    ) -> RemoteArchiveReceipt:
        verified = verify_assessment_archive(archive_path)
        raw = Path(archive_path).read_bytes()
        encrypted = encrypt_archive_bytes(raw, key, assessment_id=verified.assessment_id)
        ct_sha256 = hashlib.sha256(encrypted).hexdigest()
        ct_md5 = hashlib.md5(encrypted, usedforsecurity=False).hexdigest()

        url = self.target.object_url(f"{verified.assessment_id}/{Path(archive_path).name}.enc")
        headers = {
            "Content-Type": "application/octet-stream",
            "x-amz-content-sha256": ct_sha256,
        }
        resp = self.put_object(url, headers, encrypted)
        returned_sha = str(resp.get("sha256", "")).strip()
        returned_etag = str(resp.get("etag", "")).strip('"')
        if returned_sha and returned_sha != ct_sha256:
            raise RemoteArchiveError("remote upload SHA-256 verification failed")
        if returned_etag and returned_etag != ct_md5:
            raise RemoteArchiveError("remote upload ETag verification failed")
        if not returned_sha and not returned_etag:
            raise RemoteArchiveError("remote upload response lacked sha256 or etag proof")

        return RemoteArchiveReceipt(
            url=url,
            assessment_id=verified.assessment_id,
            ciphertext_sha256=ct_sha256,
            ciphertext_size=len(encrypted),
            etag=returned_etag,
            verified=True,
        )
