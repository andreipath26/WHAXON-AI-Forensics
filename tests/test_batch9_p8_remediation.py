"""Synthetic qualification for the bounded, review-only P8 remediation lifecycle."""
from __future__ import annotations

import json

import pytest

from whaxon.core.remediation import (
    RemediationDiff,
    RemediationProvenance,
    RemediationRequest,
    RollbackMetadata,
    build_remediation_proposal,
    decide_remediation,
    normalize_remediation_request,
    validate_remediation_proposal,
)


def _request() -> RemediationRequest:
    return RemediationRequest(
        request_id="req-1", subject_id="finding-7", remediation_kind="config",
        requested_by="operator", provenance=RemediationProvenance(
            "finding", "finding-7", ("evidence-1",), "sha256:abc", "2026-12-22T00:00:00Z"
        ),
    )


def _proposal():
    return build_remediation_proposal(
        _request(), [RemediationDiff("/headers/X-Frame-Options", None, "DENY")],
        RollbackMetadata("restore-snapshot", "snapshot-1", "service-1", "owner-1"),
    )


def test_normalization_requires_provenance_and_preserves_no_secret_request_shape():
    request = normalize_remediation_request({
        "request_id": "req-2", "subject_id": "finding-8", "remediation_kind": "config",
        "requested_by": "operator", "provenance": {
            "source_type": "finding", "source_id": "finding-8", "evidence_refs": ["ev-2"]
        },
    })
    assert request.provenance.evidence_refs == ("ev-2",)
    assert "secret" not in json.dumps(request.to_dict()).lower()
    with pytest.raises(ValueError, match="provenance"):
        normalize_remediation_request({"request_id": "r"})


def test_proposal_is_deterministic_review_only_and_contains_rollback_metadata():
    first = _proposal()
    second = _proposal()
    assert first.proposal_id == second.proposal_id
    document = first.to_dict()
    assert document["review_only"] is True
    assert document["execution_authorized"] is False
    assert document["rollback"]["available"] is True
    json.dumps(document)


def test_validation_and_explicit_approval_are_separate():
    proposal = _proposal()
    validation = validate_remediation_proposal(proposal, supported_kinds={"config"})
    assert validation.status == "valid"
    pending = decide_remediation(proposal, validation, approver="reviewer", approve=False)
    assert pending.state == "rejected"
    approved = decide_remediation(proposal, validation, approver="reviewer")
    assert approved.state == "approved"
    assert approved.to_dict()["approved_by"] == "reviewer"


def test_unsupported_and_uncertain_outcomes_fail_closed():
    proposal = _proposal()
    unsupported = validate_remediation_proposal(proposal, supported_kinds={"package"})
    assert unsupported.status == "unsupported"
    assert decide_remediation(proposal, unsupported, approver="reviewer").state == "blocked"

    uncertain = validate_remediation_proposal(proposal, validator=lambda _: None)
    assert uncertain.status == "uncertain"
    assert decide_remediation(proposal, uncertain, approver="reviewer").state == "blocked"


def test_incomplete_rollback_is_unsupported_and_validator_errors_are_uncertain():
    proposal = build_remediation_proposal(
        _request(), [RemediationDiff("/x", "old", "new")], RollbackMetadata("manual")
    )
    assert validate_remediation_proposal(proposal).status == "unsupported"
    complete = _proposal()
    result = validate_remediation_proposal(complete, validator=lambda _: 1 / 0)
    assert result.status == "uncertain"
    with pytest.raises(ValueError):
        RemediationDiff("/x", "a", "b", operation="execute")
