"""Tests for Batch 11 items 5-10: fs confinement, process isolation, privilege sep, export, lifecycle, readiness."""
from __future__ import annotations

import pytest

from whaxon.core.evidence_export import export_redacted_evidence_bundle
from whaxon.core.finding_lifecycle import FindingLifecycleHistory
from whaxon.core.fs_confinement import FilesystemConfinementError, TaskFilesystemSandbox
from whaxon.core.privilege_separation import PrivilegeSeparationError, PrivilegeSeparationPolicy
from whaxon.core.process_isolation import ProcessIsolationSpec
from whaxon.core.report_readiness import evaluate_report_readiness


def test_isolation_export_lifecycle_and_readiness(tmp_path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    ro = ws / "ro"
    ro.mkdir()
    sb = TaskFilesystemSandbox(workspace_dir=ws, read_only_dirs=(ro,))
    assert sb.resolve_write_path("out.txt").parent == ws.resolve()
    with pytest.raises(FilesystemConfinementError, match="escapes"):
        sb.resolve_write_path("../escape.txt")
    with pytest.raises(FilesystemConfinementError, match="read-only"):
        sb.resolve_write_path("ro/file.txt")
    sb.cleanup()
    assert not ws.exists()

    env = ProcessIsolationSpec().sanitized_env({"PATH": "/usr/bin", "AWS_SECRET_ACCESS_KEY": "nope"})
    assert "AWS_SECRET_ACCESS_KEY" not in env

    with pytest.raises(PrivilegeSeparationError, match="root"):
        PrivilegeSeparationPolicy(worker_uid=0).assert_unprivileged_worker()
    PrivilegeSeparationPolicy(worker_uid=1000).assert_unprivileged_worker()

    exp = export_redacted_evidence_bundle(
        assessment_id="a1",
        records=[{"token": "secret-123"}],
        output_path=tmp_path / "export" / "ev.json",
    )
    assert len(exp["sha256"]) == 64

    hist = FindingLifecycleHistory()
    hist.record_transition(finding_id="f1", from_state="candidate", to_state="verified", actor="engine", reason="confirmed")
    assert hist.history_for("f1")[0].to_state == "verified"

    blocked = evaluate_report_readiness(
        unresolved_uncertain_attempts=1,
        missing_evidence_refs=[],
        coverage_omissions_disclosed=True,
    )
    assert blocked["ready"] is False
    ready = evaluate_report_readiness(
        unresolved_uncertain_attempts=0,
        missing_evidence_refs=[],
        coverage_omissions_disclosed=True,
    )
    assert ready["ready"] is True
