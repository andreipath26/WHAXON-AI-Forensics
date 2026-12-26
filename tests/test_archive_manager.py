"""Tests for archive catalog manager: search, idempotent delete, orphan cleanup, retention."""
from __future__ import annotations

import time

from whaxon.core.archive_manager import ArchiveCatalogManager


def test_archive_manager_lifecycle(tmp_path) -> None:
    arch_dir = tmp_path / "archives"
    arch_dir.mkdir()
    f1 = arch_dir / "a1.tar.gz"
    f1.write_bytes(b"archive-1")
    orphan = arch_dir / "stale.tmp"
    orphan.write_bytes(b"orphan")

    mgr = ArchiveCatalogManager(tmp_path / "catalog.db", arch_dir)
    old_ts = time.time() - (100 * 86400)
    entry = mgr.register_archive(assessment_id="a-1", file_path=f1, retention_days=30, created_at=old_ts)

    assert mgr.statistics()["archive_count"] == 1
    assert mgr.cleanup_orphans() == ["stale.tmp"]
    assert not orphan.exists()

    expired = mgr.enforce_retention()
    assert expired == [entry.archive_id]
    assert not f1.exists()
    assert mgr.delete_idempotent(entry.archive_id) is False
