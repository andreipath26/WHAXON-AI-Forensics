"""P1 regression coverage for trusted IPC UID publication boundaries."""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from whaxon.core.provider_authorization import _write_trusted_uid_file


def test_write_uid_uses_regular_file_and_restrictive_mode(tmp_path: Path):
    target = tmp_path / "peer.uid"

    _write_trusted_uid_file(str(target), os.geteuid())

    assert target.read_text(encoding="ascii") == f"{os.geteuid()}\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o444


def test_write_uid_rejects_preexisting_symlink(tmp_path: Path):
    target = tmp_path / "real.uid"
    target.write_text("unchanged\n", encoding="ascii")
    link = tmp_path / "peer.uid"
    link.symlink_to(target)

    with pytest.raises(OSError):
        _write_trusted_uid_file(str(link), 123)

    assert target.read_text(encoding="ascii") == "unchanged\n"


def test_write_uid_rejects_symlinked_parent(tmp_path: Path):
    real_parent = tmp_path / "real"
    real_parent.mkdir()
    linked_parent = tmp_path / "linked"
    linked_parent.symlink_to(real_parent, target_is_directory=True)

    with pytest.raises(RuntimeError, match="not a real directory"):
        _write_trusted_uid_file(str(linked_parent / "peer.uid"), 123)


@pytest.mark.parametrize("uid", [-1, True, "1000"])
def test_write_uid_rejects_invalid_uid(tmp_path: Path, uid):
    with pytest.raises(ValueError, match="UID is invalid"):
        _write_trusted_uid_file(str(tmp_path / "peer.uid"), uid)
