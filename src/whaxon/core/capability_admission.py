"""Pure, review-gated admission checks for provider capability metadata.

Admission is a descriptive decision only.  It consumes an existing
``CapabilityManifest`` and ``CapabilityRecord`` and never registers, installs,
activates, authorizes, or executes a provider.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .capabilities import CapabilityManifest
from .capability_onboarding import CapabilityRecord

READINESS_LEVELS = {
    "registered": 0,
    "installed": 1,
    "smoke_tested": 2,
    "lab_validated": 3,
    "end_to_end_verified": 4,
}
RISK_LEVELS = {"unknown": 0, "low": 1, "moderate": 2, "high": 3, "critical": 4}
VERIFICATION_LEVELS = {
    "unverified": 0,
    "reviewed": 1,
    "tested": 2,
    "lab_verified": 3,
    "production_verified": 4,
}
IMPLEMENTATION_LEVELS = {"unknown": 0, "planned": 1, "partial": 2, "verified": 3, "not_applicable": 0}


@dataclass(frozen=True)
class AdmissionPolicy:
    """The operator/environment constraints used for one admission decision."""

    operator_reviewed: bool = False
    allowed_licenses: tuple[str, ...] = ()
    allowed_platforms: tuple[str, ...] = ()
    required_platform: str = ""
    allowed_versions: tuple[str, ...] = ()
    required_version: str = ""
    minimum_readiness: str = "registered"
    maximum_risk: str = "moderate"
    minimum_verification: str = "reviewed"
    require_verified_implementation: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.operator_reviewed, bool):
            raise TypeError("operator_reviewed must be a bool")
        for name in ("allowed_licenses", "allowed_platforms", "allowed_versions"):
            value = getattr(self, name)
            if isinstance(value, str) or any(not isinstance(item, str) or not item for item in value):
                raise ValueError(f"{name} must be a sequence of non-empty strings")
            if len(value) != len(set(value)):
                raise ValueError(f"{name} must contain unique values")
        if self.minimum_readiness not in READINESS_LEVELS:
            raise ValueError("unsupported minimum_readiness")
        if self.maximum_risk not in RISK_LEVELS:
            raise ValueError("unsupported maximum_risk")
        if self.minimum_verification not in VERIFICATION_LEVELS:
            raise ValueError("unsupported minimum_verification")


@dataclass(frozen=True)
class CapabilityAdmission:
    """Deterministic, non-authorizing result of an admission evaluation."""

    admitted: bool
    capability_id: str
    provider_id: str
    provider_version: str
    manifest_fingerprint: str
    reasons: tuple[str, ...]

    @property
    def blocked(self) -> bool:
        return not self.admitted

    def to_dict(self) -> dict[str, Any]:
        return {
            "admitted": self.admitted,
            "blocked": self.blocked,
            "capability_id": self.capability_id,
            "provider_id": self.provider_id,
            "provider_version": self.provider_version,
            "manifest_fingerprint": self.manifest_fingerprint,
            "reasons": list(self.reasons),
        }


def _version_matches(actual: str, expected: str) -> bool:
    """Compare versions conservatively while tolerating a conventional ``v`` prefix."""
    def normalize(value: str) -> str:
        normalized = value.strip().casefold()
        return normalized[1:] if normalized.startswith("v") else normalized

    return normalize(actual) == normalize(expected)


def evaluate_capability_admission(
    manifest: CapabilityManifest,
    onboarding: CapabilityRecord,
    policy: AdmissionPolicy | None = None,
) -> CapabilityAdmission:
    """Evaluate a manifest/record pair without changing any application state.

    Every failed check is returned in a fixed order.  Consequently callers can
    show the same explanation for the same inputs regardless of registry order.
    An admitted result is still not execution authorization.
    """
    if not isinstance(manifest, CapabilityManifest):
        raise TypeError("manifest must be a CapabilityManifest")
    if not isinstance(onboarding, CapabilityRecord):
        raise TypeError("onboarding must be a CapabilityRecord")
    policy = policy or AdmissionPolicy()
    reasons: list[str] = []

    if not policy.operator_reviewed:
        reasons.append("operator_review_required")
    if manifest.capability_id != onboarding.capability_id:
        reasons.append("capability_id_mismatch")
    implementation = onboarding.implementation
    if implementation.provider_id != manifest.provider_id:
        reasons.append("provider_id_mismatch")
    if manifest.capability_id not in implementation.capability_ids:
        reasons.append("implementation_capability_unbound")
    if onboarding.license.casefold() == "unknown":
        reasons.append("license_unknown")
    elif policy.allowed_licenses and onboarding.license not in policy.allowed_licenses:
        reasons.append("license_not_allowlisted")

    declared_platforms = set(manifest.platforms)
    metadata_platforms = set(onboarding.platforms)
    if declared_platforms and metadata_platforms and not declared_platforms & metadata_platforms:
        reasons.append("platform_manifest_metadata_mismatch")
    if policy.required_platform and (
        policy.required_platform not in declared_platforms and policy.required_platform not in metadata_platforms
    ):
        reasons.append("required_platform_unsupported")
    if policy.allowed_platforms:
        if not (declared_platforms | metadata_platforms) & set(policy.allowed_platforms):
            reasons.append("platform_not_allowlisted")
    elif not declared_platforms and not metadata_platforms:
        reasons.append("platform_unknown")

    if onboarding.version.casefold() == "unknown" or not _version_matches(manifest.provider_version, onboarding.version):
        reasons.append("version_mismatch")
    if policy.required_version and not _version_matches(manifest.provider_version, policy.required_version):
        reasons.append("required_version_mismatch")
    if policy.allowed_versions and not any(_version_matches(manifest.provider_version, item) for item in policy.allowed_versions):
        reasons.append("version_not_allowlisted")

    if READINESS_LEVELS[manifest.readiness] < READINESS_LEVELS[policy.minimum_readiness]:
        reasons.append("readiness_below_minimum")
    if onboarding.risk == "unknown":
        reasons.append("risk_unknown")
    elif RISK_LEVELS[onboarding.risk] > RISK_LEVELS[policy.maximum_risk]:
        reasons.append("risk_exceeds_maximum")
    if VERIFICATION_LEVELS[onboarding.verification] < VERIFICATION_LEVELS[policy.minimum_verification]:
        reasons.append("verification_below_minimum")
    if policy.require_verified_implementation and implementation.status != "verified":
        reasons.append("implementation_not_verified")

    if not reasons:
        reasons.append("admitted_compatible")
    return CapabilityAdmission(
        admitted=not any(reason != "admitted_compatible" for reason in reasons),
        capability_id=manifest.capability_id,
        provider_id=manifest.provider_id,
        provider_version=manifest.provider_version,
        manifest_fingerprint=manifest.fingerprint,
        reasons=tuple(reasons),
    )


# Short aliases make the contract convenient without introducing a registry API.
CapabilityAdmissionPolicy = AdmissionPolicy
admit_capability = evaluate_capability_admission
