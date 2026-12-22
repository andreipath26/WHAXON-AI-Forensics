"""Synthetic qualification for immutable P8 remediation audit evidence."""
from __future__ import annotations

import json

import pytest

from whaxon.core.remediation import (
    RemediationApproval,
    RemediationDiff,
    RemediationProvenance,
    RemediationRequest,
    RollbackMetadata,
    ValidationResult,
    build_remediation_proposal,
)
from whaxon.core.remediation_audit import (
    ApplicationOutcome,
    FindingProvenance,
    RecoveryState,
    VerificationResult,
    create_remediation_audit,
    record_application,
    record_approval,
    record_recovery,
    record_validation,
    record_verification,
)


def _proposal():
    request = RemediationRequest(
        "req-audit", "finding-audit", "config", "operator",
        RemediationProvenance("finding", "finding-audit", ("evidence-a",)),
    )
    return build_remediation_proposal(
        request, (RemediationDiff("/headers/X-Test", None, "safe"),),
        RollbackMetadata("snapshot", "snap-a", "target-a", "recovery-a"),
    )


def _finding():
    return FindingProvenance("finding-audit", "scanner", "scan-a", ("evidence-a",))


def test_audit_links_chain_and_is_json_serializable():
    record = create_remediation_audit(_finding(), _proposal())
    record = record_validation(record, ValidationResult("valid", ("policy",)))
    record = record_approval(record, RemediationApproval(record.proposal_id, "approved", "reviewer"))
    record = record_application(record, ApplicationOutcome("outcome-a", "applied", "executor"))
    record = record_verification(record, VerificationResult("verification-a", "verified", "auditor"))
    assert record.status == "verified"
    document = record.to_dict()
    assert document["finding"]["finding_id"] == "finding-audit"
    assert document["proposal_id"] == _proposal().proposal_id
    assert document["validation"]["status"] == "valid"
    assert document["approval"]["approved_by"] == "reviewer"
    assert document["application"]["outcome_id"] == "outcome-a"
    assert document["verification"]["verification_id"] == "verification-a"
    assert json.loads(record.to_json())["read_only"] is True


def test_missing_identity_and_mismatched_links_fail_closed():
    with pytest.raises(ValueError):
        FindingProvenance("", "scanner", "scan-a")
    with pytest.raises(ValueError):
        create_remediation_audit(_finding(), "")
    with pytest.raises(ValueError, match="subject_id"):
        create_remediation_audit(
            FindingProvenance("other", "scanner", "scan-a"), _proposal()
        )
    record = create_remediation_audit(_finding(), _proposal())
    with pytest.raises(ValueError, match="proposal_id"):
        record_approval(record, RemediationApproval("different", "approved", "reviewer"))


def test_statuses_are_distinct_and_prerequisites_are_enforced():
    record = create_remediation_audit(_finding(), _proposal())
    with pytest.raises(ValueError, match="approved"):
        record_application(record, ApplicationOutcome("o", "applied", "executor"))
    record = record_validation(record, ValidationResult("uncertain", reason="validator unavailable"))
    assert record.status == "uncertain"
    with pytest.raises(ValueError, match="valid"):
        record_approval(record, RemediationApproval(record.proposal_id, "approved", "reviewer"))


def test_recovery_is_a_new_immutable_record_and_terminal_rollback_is_explicit():
    record = create_remediation_audit(_finding(), _proposal())
    record = record_validation(record, ValidationResult("valid"))
    record = record_approval(record, RemediationApproval(record.proposal_id, "approved", "reviewer"))
    record = record_application(record, ApplicationOutcome("o", "failed", "executor", "timeout"))
    rolled = record_recovery(record, RecoveryState("rolled_back", "rb-a", "recovery-owner"))
    assert record.status == "failed"
    assert rolled.status == "rolled_back"
    with pytest.raises(ValueError, match="terminal"):
        rolled.advance("verified")
