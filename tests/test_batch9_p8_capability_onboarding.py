"""Batch 9 P8: source-backed capability/tool onboarding."""
from __future__ import annotations

import pytest

from whaxon.core.capability_onboarding import (
    CapabilityRecord,
    CapabilityRegistry,
    ImplementationStatus,
    SourceReference,
    UpstreamClaim,
)


def _record(version: str = "1.0.0") -> CapabilityRecord:
    source = SourceReference("https://example.test/tool/docs", title="Upstream docs", locator="#capability")
    return CapabilityRecord(
        capability_id="tool.example.scan",
        name="Example scan",
        upstream_claim=UpstreamClaim("Upstream advertises deterministic scanning", ("scan",), version, (source,)),
        implementation=ImplementationStatus(
            "WHAXON exposes the capability through its provider boundary", "verified",
            provider_id="whaxon.example", capability_ids=("tool.example.scan",), evidence=(source,),
        ),
        verification="lab_verified", authorization="signed scope and operator approval required",
        license="Apache-2.0", version=version, maintenance="upstream maintained", platforms=("linux", "macos"),
        risk="moderate",
    )


def test_record_keeps_upstream_and_whaxon_claims_and_round_trips() -> None:
    record = _record()
    restored = CapabilityRecord.from_dict(record.to_dict())
    assert restored == record
    assert restored.upstream_claim.sources[0].url.startswith("https://")
    assert restored.implementation.provider_id == "whaxon.example"
    assert record.fingerprint == restored.fingerprint


def test_registry_digest_and_drift_are_deterministic() -> None:
    baseline = CapabilityRegistry([_record()])
    candidate = CapabilityRegistry([_record("2.0.0")])
    report = baseline.report_drift(candidate)
    assert report.has_drift is True
    assert report.changes[0].kind == "changed"
    assert report.changes[0].fields == ("upstream_claim", "version")
    assert report.to_dict() == baseline.report_drift(candidate).to_dict()
    assert baseline.digest == CapabilityRegistry([_record()]).digest


def test_added_and_removed_capabilities_are_reported_in_id_order() -> None:
    baseline = CapabilityRegistry([_record()])
    other = _record()
    other = CapabilityRecord.from_dict({**other.to_dict(), "capability_id": "tool.z"})
    report = baseline.report_drift([other])
    assert [(item.capability_id, item.kind) for item in report.changes] == [
        ("tool.example.scan", "removed"), ("tool.z", "added")
    ]


def test_registry_never_installs_or_activates_and_ids_are_immutable() -> None:
    registry = CapabilityRegistry([_record()])
    with pytest.raises(RuntimeError, match="never installs"):
        registry.install("tool.example.scan")
    with pytest.raises(RuntimeError, match="never activates"):
        registry.activate("tool.example.scan")
    with pytest.raises(ValueError, match="immutable"):
        registry.register(_record("9.0.0"))


def test_source_and_risk_metadata_are_required_and_validated() -> None:
    with pytest.raises(ValueError, match="absolute http"):
        SourceReference("local-file")
    with pytest.raises(ValueError, match="risk level"):
        CapabilityRecord.from_dict({**_record().to_dict(), "risk": "unbounded"})
