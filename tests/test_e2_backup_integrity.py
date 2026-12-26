"""E2 backup integrity contract regressions."""
from __future__ import annotations

import json
import sqlite3

import pytest
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whaxon.core.state_snapshot import (
    create_offline_snapshot,
    restore_offline_snapshot,
    sign_offline_snapshot,
    verify_offline_snapshot,
)


def _state(path):
    path.mkdir()
    with sqlite3.connect(path / "whaxon.db") as connection:
        connection.execute("CREATE TABLE marker (value TEXT)")
        connection.execute("INSERT INTO marker VALUES ('fixture')")
    (path / "evidence").mkdir()
    (path / "evidence" / "record.txt").write_text("bounded fixture\n", encoding="utf-8")


def _public(raw):
    return Ed25519PrivateKey.from_private_bytes(raw).public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw,
    )


def test_signed_snapshot_requires_external_key_and_verifies_manifest(tmp_path):
    source = tmp_path / "source"
    snapshot = tmp_path / "snapshot"
    _state(source)
    create_offline_snapshot(source, snapshot)

    key = bytes(range(32))
    result = sign_offline_snapshot(
        snapshot,
        key_id="anchor-2026-01",
        signing_key=key,
        first_used_at="2026-01-01T00:00:00Z",
    )

    assert result["integrity_signature_verified"] is True
    assert result["integrity_key_id"] == "anchor-2026-01"
    with pytest.raises(ValueError, match="requires a verification key"):
        verify_offline_snapshot(snapshot)
    verified = verify_offline_snapshot(
        snapshot,
        integrity_key=_public(key),
        expected_key_id="anchor-2026-01",
    )
    assert verified["integrity_signature_verified"] is True
    assert json.loads((snapshot / "e5-snapshot-integrity.json").read_text())[
        "first_used_at"
    ] == "2026-01-01T00:00:00Z"


def test_snapshot_key_rotation_is_explicit_and_old_key_cannot_verify_new_envelope(tmp_path):
    source = tmp_path / "source"
    snapshot = tmp_path / "snapshot"
    _state(source)
    create_offline_snapshot(source, snapshot)
    old_key = bytes(range(32))
    new_key = bytes(range(32, 64))
    sign_offline_snapshot(snapshot, key_id="anchor-old", signing_key=old_key)

    with pytest.raises(ValueError, match="new key_id"):
        sign_offline_snapshot(
            snapshot, key_id="anchor-old", signing_key=new_key, previous_key=old_key,
        )

    rotated = sign_offline_snapshot(
        snapshot, key_id="anchor-new", signing_key=new_key, previous_key=old_key,
    )
    assert rotated["integrity_key_id"] == "anchor-new"
    envelope = json.loads((snapshot / "e5-snapshot-integrity.json").read_text())
    assert envelope["rotates_key_id"] == "anchor-old"
    with pytest.raises(ValueError, match="verification failed"):
        verify_offline_snapshot(snapshot, integrity_key=_public(old_key))
    assert verify_offline_snapshot(
        snapshot, integrity_key=_public(new_key), expected_key_id="anchor-new",
    )["integrity_signature_verified"] is True


def test_restore_requires_signature_key_and_does_not_copy_detached_envelope(tmp_path):
    source = tmp_path / "source"
    snapshot = tmp_path / "snapshot"
    restored = tmp_path / "restored"
    _state(source)
    create_offline_snapshot(source, snapshot)
    key = bytes(range(32))
    sign_offline_snapshot(snapshot, key_id="anchor", signing_key=key)

    with pytest.raises(ValueError, match="requires a verification key"):
        restore_offline_snapshot(snapshot, restored)
    result = restore_offline_snapshot(
        snapshot, restored, integrity_key=_public(key), expected_key_id="anchor",
    )
    assert result["integrity_signature_verified"] is True
    assert (restored / "whaxon.db").is_file()
    assert not (restored / "e5-snapshot-integrity.json").exists()
