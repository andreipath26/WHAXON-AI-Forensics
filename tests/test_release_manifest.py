"""Tests for pinned container dependencies, offline wheelhouse, and build revision (A239, A247, A249, A251)."""
from __future__ import annotations

import pytest

from whaxon.core.release_manifest import (
    ReleaseManifestError,
    build_revision_info,
    verify_offline_wheelhouse,
    verify_pinned_requirements,
)


def test_verify_pinned_requirements_rejects_unpinned() -> None:
    pinned = verify_pinned_requirements("# comment\nflask==3.1.0\ncryptography==44.0.0\n")
    assert pinned == ["flask==3.1.0", "cryptography==44.0.0"]
    with pytest.raises(ReleaseManifestError, match="unpinned"):
        verify_pinned_requirements("flask>=3.0\n")


def test_verify_offline_wheelhouse_and_revision(tmp_path) -> None:
    (tmp_path / "whaxon-1.0.0-py3-none-any.whl").write_bytes(b"wheel-data")
    ok = verify_offline_wheelhouse(tmp_path, ("whaxon",))
    assert ok.ok is True
    assert "whaxon-1.0.0-py3-none-any.whl" in ok.wheel_digests

    missing = verify_offline_wheelhouse(tmp_path, ("whaxon", "flask"))
    assert missing.ok is False
    assert missing.missing_packages == ("flask",)

    rev = build_revision_info(version="1.0.0", commit_sha="a46bdc2")
    assert rev == {"version": "1.0.0", "commit_sha": "a46bdc2", "dirty": False}
