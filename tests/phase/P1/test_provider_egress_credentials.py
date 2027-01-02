"""P1 adversarial coverage for broker capability-key materialization."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from whaxon.core.provider_egress_service import _read_credential_bytes, _write_runtime_key


def test_credential_reader_rejects_symlink(tmp_path: Path):
    target = tmp_path / "real-key"
    target.write_bytes(b"broker-secret")
    link = tmp_path / "capability-key"
    link.symlink_to(target)

    with pytest.raises(OSError):
        _read_credential_bytes(link)


def test_runtime_key_writer_rejects_symlink_and_enforces_mode(tmp_path: Path):
    target = tmp_path / "outside"
    target.write_bytes(b"do-not-overwrite")
    link = tmp_path / "capability.key"
    link.symlink_to(target)
    key = b"n" * 32

    with pytest.raises(OSError):
        _write_runtime_key(link, key)
    assert target.read_bytes() == b"do-not-overwrite"

    runtime = tmp_path / "runtime.key"
    _write_runtime_key(runtime, key)
    assert runtime.read_bytes() == key
    assert os.stat(runtime).st_mode & 0o777 == 0o600


def test_credential_reader_rejects_directory(tmp_path: Path):
    with pytest.raises(RuntimeError, match="regular file"):
        _read_credential_bytes(tmp_path)


def test_credential_reader_rejects_oversized_key(tmp_path: Path):
    credential = tmp_path / "capability-key"
    credential.write_bytes(b"x" * 4097)

    with pytest.raises(RuntimeError, match="too large"):
        _read_credential_bytes(credential)

