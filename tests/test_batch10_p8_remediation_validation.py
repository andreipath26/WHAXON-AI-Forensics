"""Qualification for the bounded offline remediation snapshot validator."""
from __future__ import annotations

from whaxon.core.remediation import (
    RemediationDiff,
    RemediationProvenance,
    RemediationRequest,
    RollbackMetadata,
    build_remediation_proposal,
)
from whaxon.core.remediation_validation import (
    ImmutableRemediationSnapshot,
    validate_remediation_against_snapshot,
)


def _proposal(*, constraints=None, kind="config", operation="add", before=None):
    request = RemediationRequest(
        request_id="req-10", subject_id="finding-10", remediation_kind=kind,
        requested_by="operator", constraints=constraints or {},
        provenance=RemediationProvenance("finding", "finding-10", ("ev-10",)),
    )
    return build_remediation_proposal(
        request, [RemediationDiff("/headers/X-Frame-Options", before, "DENY", operation=operation)],
        RollbackMetadata("restore-snapshot", "snap-10", "service-10"),
    )


def _snapshot(**kwargs):
    return ImmutableRemediationSnapshot(
        "snap-10", "finding-10", {"headers": {}}, kwargs or {"target_id": "api-10"}
    )


def test_validates_exact_before_after_shape_without_mutating_snapshot():
    proposal = _proposal(constraints={"target_id": "api-10"})
    snapshot = _snapshot(target_id="api-10")
    result = validate_remediation_against_snapshot(proposal, snapshot, supported_kinds={"config"})
    assert result.status == "valid"
    assert snapshot.to_dict()["values"] == {"headers": {}}
    assert result.to_dict()["checks"] == ["snapshot_identity", "context", "diffs"]


def test_missing_or_ambiguous_context_is_uncertain():
    proposal = _proposal(constraints={"required_context": ["target_id"]})
    assert validate_remediation_against_snapshot(proposal, _snapshot()).status == "uncertain"
    ambiguous = _snapshot(target_id=["api-10", "api-11"])
    assert validate_remediation_against_snapshot(proposal, ambiguous).status == "uncertain"


def test_context_and_before_value_mismatches_are_invalid():
    proposal = _proposal(constraints={"target_id": "api-10"}, operation="replace", before=None)
    mismatch = _snapshot(target_id="other-api")
    assert validate_remediation_against_snapshot(proposal, mismatch).status == "invalid"
    changed = _proposal(constraints={"target_id": "api-10"}, operation="replace", before="SAMEORIGIN")
    changed = build_remediation_proposal(
        changed.request, [RemediationDiff("/headers/X-Frame-Options", "SAMEORIGIN", "DENY")], changed.rollback
    )
    assert validate_remediation_against_snapshot(changed, ImmutableRemediationSnapshot(
        "snap-10", "finding-10", {"headers": {"X-Frame-Options": "DENY"}}, {"target_id": "api-10"}
    )).status == "invalid"


def test_unsupported_kind_and_missing_path_are_explicit():
    proposal = _proposal(kind="package")
    assert validate_remediation_against_snapshot(proposal, _snapshot(), supported_kinds={"config"}).status == "unsupported"
    missing = _proposal(operation="replace", before="old")
    assert validate_remediation_against_snapshot(missing, ImmutableRemediationSnapshot(
        "snap-10", "finding-10", {"other": {}}, {"target_id": "api-10"}
    )).status == "uncertain"


def test_mapping_input_is_copied_and_snapshot_is_frozen():
    source = {
        "snapshot_id": "snap-10", "subject_id": "finding-10",
        "values": {"headers": {}}, "context": {"target_id": "api-10"},
    }
    snapshot = ImmutableRemediationSnapshot(**{key: source[key] for key in ("snapshot_id", "subject_id", "values", "context")})
    source["values"]["headers"]["other"] = "changed"
    assert snapshot.to_dict()["values"] == {"headers": {}}
    try:
        snapshot.values["new"] = "nope"
    except TypeError:
        pass
    else:
        raise AssertionError("snapshot values must be immutable")
    assert snapshot.digest
