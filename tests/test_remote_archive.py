"""Tests for encrypted S3-compatible remote archival (A209, A210, A212)."""
from __future__ import annotations

import hashlib

import pytest

from whaxon.core.archive_bundle import create_assessment_archive
from whaxon.core.remote_archive import (
    RemoteArchiveClient,
    RemoteArchiveError,
    S3ArchiveTarget,
    decrypt_archive_bytes,
    encrypt_archive_bytes,
)


def test_encrypt_decrypt_roundtrip_and_aad_binding() -> None:
    key = b"k" * 32
    blob = encrypt_archive_bytes(b"archive-bytes", key, assessment_id="a-1")
    assert decrypt_archive_bytes(blob, key, assessment_id="a-1") == b"archive-bytes"

    with pytest.raises(RemoteArchiveError, match="authentication failed"):
        decrypt_archive_bytes(blob, key, assessment_id="a-2")


def test_remote_archive_upload_verifies_digest_and_rejects_mismatch(tmp_path) -> None:
    src = tmp_path / "assess"
    src.mkdir()
    (src / "summary.txt").write_text("ok", encoding="utf-8")
    bundle = tmp_path / "bundle.tar.gz"
    create_assessment_archive(src, bundle, assessment_id="assess-7")

    target = S3ArchiveTarget(endpoint="https://s3.example.com", bucket="whaxon-vault")
    key = b"z" * 32

    def _ok_put(url, headers, body):
        return {"sha256": hashlib.sha256(body).hexdigest(), "etag": hashlib.md5(body).hexdigest()}

    client = RemoteArchiveClient(target=target, put_object=_ok_put)
    receipt = client.upload_encrypted_archive(bundle, key=key)
    assert receipt.verified is True
    assert receipt.url == "https://s3.example.com/whaxon-vault/whaxon-archives/assess-7/bundle.tar.gz.enc"

    bad_client = RemoteArchiveClient(
        target=target,
        put_object=lambda _u, _h, _b: {"sha256": "0" * 64},
    )
    with pytest.raises(RemoteArchiveError, match="SHA-256 verification failed"):
        bad_client.upload_encrypted_archive(bundle, key=key)
