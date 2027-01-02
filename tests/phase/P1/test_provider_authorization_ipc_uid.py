from __future__ import annotations

import os
import stat

import pytest

from whaxon.core.provider_authorization import _write_trusted_uid_file
from whaxon.core.provider_authorization_ipc import _read_uid


def test_uid_writer_and_reader_use_protected_regular_file(tmp_path):
    path = tmp_path / "core.uid"

    _write_trusted_uid_file(path, os.geteuid())

    assert _read_uid(str(path)) == os.geteuid()
    assert stat.S_IMODE(path.stat().st_mode) == 0o444


def test_uid_reader_rejects_symlink_and_directory(tmp_path):
    target = tmp_path / "real.uid"
    target.write_text("123\n", encoding="ascii")
    link = tmp_path / "link.uid"
    link.symlink_to(target)

    with pytest.raises((OSError, RuntimeError)):
        _read_uid(str(link))
    with pytest.raises((OSError, RuntimeError)):
        _read_uid(str(tmp_path))


def test_uid_reader_rejects_writable_or_malformed_files(tmp_path):
    writable = tmp_path / "writable.uid"
    writable.write_text("123\n", encoding="ascii")
    writable.chmod(0o644)
    with pytest.raises(RuntimeError):
        _read_uid(str(writable))

    malformed = tmp_path / "malformed.uid"
    malformed.write_text("uid=123\n", encoding="ascii")
    malformed.chmod(0o444)
    with pytest.raises(RuntimeError):
        _read_uid(str(malformed))
