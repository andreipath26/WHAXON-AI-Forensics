"""Regression guard for the bounded G07 backup/restore controlled lab."""
from __future__ import annotations

from scripts.qualify_g07_backup_restore_lab import run_lab


def test_g07_backup_restore_controlled_lab_is_fully_passed():
    report = run_lab(candidate_sha="test-candidate", version="test-version")
    assert report["result"] == "passed"
    assert report["target_policy"] == {
        "external_targets": False,
        "network_access": False,
        "fixture_cidr": "192.0.2.0/24",
    }
    assert {item["id"] for item in report["checks"]} == {
        "source_queue_seed",
        "external_manifest_anchor",
        "standalone_snapshot",
        "interruption_cleanup",
        "queue_reconciliation",
        "identity_preservation",
        "private_restore_permissions",
    }
    assert all(item["status"] == "passed" for item in report["checks"])
