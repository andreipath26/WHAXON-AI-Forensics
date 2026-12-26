"""Tests for finding inspection view, assessment context, and archive journal (A179, A181, A213, A215)."""
from __future__ import annotations

from whaxon.core.archive_journal import ArchiveTransactionJournal
from whaxon.core.assessment_context import (
    build_assessment_context_view,
    build_finding_inspection_view,
)
from whaxon.core.findings import Finding


def test_finding_inspection_and_assessment_context() -> None:
    finding = Finding(kind="sqli", severity="high", source="sqlmap", data={"url": "https://a.test"})
    view = build_finding_inspection_view(finding, evidence_refs=["ev-10"])
    assert view.evidence_refs == ("ev-10",)
    assert any(ref["id"] == "CWE-89" for ref in view.knowledge_refs)

    ctx = build_assessment_context_view(
        assessment_id="assess-1",
        phase="enumeration",
        scope_summary={"targets": 2},
        coverage_summary={"executed": 1},
    )
    assert ctx["assessment_id"] == "assess-1"
    assert ctx["graph"] == {"nodes": [], "edges": []}


def test_archive_journal_recovers_interrupted_restore(tmp_path) -> None:
    stage = tmp_path / "stage-1"
    stage.mkdir()
    (stage / "partial.bin").write_bytes(b"partial")

    journal = ArchiveTransactionJournal(tmp_path / "journal.db")
    tx_id = journal.begin(assessment_id="a-1", operation="restore", staging_dir=stage, initial_status="restoring")

    recovered = journal.recover_interrupted()
    assert recovered == [tx_id]
    assert not stage.exists()
    tx = journal.get(tx_id)
    assert tx is not None
    assert tx.status == "aborted"
