"""Batch 10 P8: pure provider-admission contract tests."""
from __future__ import annotations

from whaxon.core.capabilities import CapabilityManifest
from whaxon.core.capability_admission import AdmissionPolicy, evaluate_capability_admission
from whaxon.core.capability_onboarding import (
    CapabilityRecord,
    ImplementationStatus,
    SourceReference,
    UpstreamClaim,
)


def _inputs(*, readiness="lab_validated", risk="moderate", version="1.0.0", platforms=("linux",)):
    source = SourceReference("https://example.test/tool", title="tool")
    record = CapabilityRecord(
        capability_id="tool.example.scan", name="Example scan",
        upstream_claim=UpstreamClaim("scan", ("scan",), version, (source,)),
        implementation=ImplementationStatus(
            "bound", "verified", "provider.example", ("tool.example.scan",), (source,)
        ), verification="lab_verified", license="Apache-2.0", version=version,
        maintenance="maintained", platforms=platforms, risk=risk,
    )
    manifest = CapabilityManifest(
        capability_id="tool.example.scan", provider_id="provider.example",
        provider_version=version, transports=("local_process",), platforms=platforms,
        readiness=readiness,
    )
    return manifest, record


def test_admission_requires_explicit_review_and_is_not_authorization():
    manifest, record = _inputs()
    blocked = evaluate_capability_admission(manifest, record)
    admitted = evaluate_capability_admission(manifest, record, AdmissionPolicy(operator_reviewed=True))
    assert blocked.admitted is False
    assert blocked.reasons == ("operator_review_required",)
    assert admitted.admitted is True
    assert admitted.reasons == ("admitted_compatible",)
    assert admitted.to_dict()["blocked"] is False


def test_license_platform_version_risk_and_readiness_reasons_are_stable():
    manifest, record = _inputs(readiness="registered", risk="high", version="2.0.0", platforms=("windows",))
    policy = AdmissionPolicy(
        operator_reviewed=True, allowed_licenses=("MIT",), allowed_platforms=("linux",),
        required_version="1.0.0", minimum_readiness="lab_validated", maximum_risk="low",
    )
    result = evaluate_capability_admission(manifest, record, policy)
    assert result.admitted is False
    assert result.reasons == (
        "license_not_allowlisted", "platform_not_allowlisted",
        "required_version_mismatch", "readiness_below_minimum",
        "risk_exceeds_maximum",
    )


def test_manifest_and_onboarding_bindings_are_checked_without_mutation():
    manifest, record = _inputs()
    before_manifest = manifest.fingerprint
    before_record = record.fingerprint
    mismatched = CapabilityRecord.from_dict({**record.to_dict(), "implementation": {
        **record.implementation.to_dict(), "provider_id": "other.provider",
        "capability_ids": [],
    }})
    result = evaluate_capability_admission(manifest, mismatched, AdmissionPolicy(operator_reviewed=True))
    assert result.reasons == ("provider_id_mismatch", "implementation_capability_unbound")
    assert manifest.fingerprint == before_manifest
    assert record.fingerprint == before_record


def test_unknown_license_risk_and_version_fail_closed():
    manifest, record = _inputs()
    unknown = CapabilityRecord.from_dict({**record.to_dict(), "license": "unknown", "version": "unknown", "risk": "unknown"})
    result = evaluate_capability_admission(manifest, unknown, AdmissionPolicy(operator_reviewed=True))
    assert result.admitted is False
    assert result.reasons == ("license_unknown", "version_mismatch", "risk_unknown")
