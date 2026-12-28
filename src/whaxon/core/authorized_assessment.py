"""Authorized, evidence-first assessment planning.

This module is the boundary between an operator-approved target set and the
tests WHAXON is allowed to propose.  Discovery produces candidates; it never
silently expands authorization.  Every planned check is accounted for as
planned, blocked, unsupported, or executed by the coverage ledger.
"""
from __future__ import annotations

import socket
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from .coverage_ledger import CoverageEntry, CoverageLedger
from .scope import ScopeManager
from .target_set import TargetAsset, TargetSet, build_target_set, canonicalize_target


class AuthorizedAssessmentError(ValueError):
    """Raised when an assessment plan violates the authorization contract."""


@dataclass(frozen=True)
class DiscoveredAsset:
    identity: str
    kind: str
    source: str
    authorization_status: str
    resolved_ips: tuple[str, ...] = ()
    ports: tuple[int, ...] = ()
    evidence_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "kind": self.kind,
            "source": self.source,
            "authorization_status": self.authorization_status,
            "resolved_ips": list(self.resolved_ips),
            "ports": list(self.ports),
            "evidence_refs": list(self.evidence_refs),
        }


@dataclass(frozen=True)
class PlannedCheck:
    asset_id: str
    capability_id: str
    status: str
    reason: str = ""
    objective: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "asset_id": self.asset_id,
            "capability_id": self.capability_id,
            "status": self.status,
            "reason": self.reason,
            "objective": self.objective,
        }


@dataclass
class AuthorizedAssessmentPlan:
    assessment_id: str
    target_set: TargetSet
    discovered: list[DiscoveredAsset] = field(default_factory=list)
    checks: list[PlannedCheck] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "whaxon.authorized-assessment-plan.v1",
            "assessment_id": self.assessment_id,
            "target_set": self.target_set.to_dict(),
            "discovered": [item.to_dict() for item in self.discovered],
            "checks": [item.to_dict() for item in self.checks],
        }


def build_authorized_plan(
    assessment_id: str,
    targets: Iterable[Any],
    *,
    authorization: str,
    source: str = "operator",
    exclusions: Iterable[Any] = (),
    max_assets: int = 256,
) -> AuthorizedAssessmentPlan:
    """Create a plan from explicit operator-approved targets only."""
    if not assessment_id.strip():
        raise AuthorizedAssessmentError("assessment_id is required")
    try:
        target_set = build_target_set(
            targets, exclusions, source=source, authorization=authorization, max_assets=max_assets
        )
    except ValueError as exc:
        raise AuthorizedAssessmentError(str(exc)) from exc
    return AuthorizedAssessmentPlan(assessment_id=assessment_id.strip(), target_set=target_set)


def discover_authorized_dns(
    plan: AuthorizedAssessmentPlan,
    *,
    resolver: Callable[[str, int, int, int], list[tuple[Any, ...]]] | None = None,
) -> list[DiscoveredAsset]:
    """Resolve approved domain assets and record results without widening scope.

    This deliberately does not enumerate subdomains. A caller may submit
    candidate names separately; they remain unauthorized until added to the
    target set and pass the normal scope checks.
    """
    resolver = resolver or socket.getaddrinfo
    output: list[DiscoveredAsset] = []
    for asset in plan.target_set.assets:
        if asset.kind != "domain":
            continue
        try:
            answers = resolver(asset.identity, 0, 0, 0)
            ips = tuple(sorted({str(row[4][0]) for row in answers if row and row[4]}))
            status = "authorized_resolved" if ips else "authorized_unresolved"
        except (OSError, socket.gaierror):
            ips = ()
            status = "authorized_unresolved"
        output.append(DiscoveredAsset(
            identity=asset.identity, kind=asset.kind, source="dns",
            authorization_status=status, resolved_ips=ips,
            evidence_refs=(f"dns:{plan.assessment_id}:{asset.identity}",),
        ))
    plan.discovered = output
    return output


def add_authorized_candidate(
    plan: AuthorizedAssessmentPlan,
    candidate: str,
    *,
    authorization: str,
    source: str = "operator-approved-discovery",
) -> TargetAsset:
    """Return the canonical candidate after requiring explicit authorization.

    The existing plan remains immutable in scope. The caller must rebuild a
    new plan with the returned identity; this prevents discovery from silently
    expanding a live assessment.
    """
    if not authorization.strip():
        raise AuthorizedAssessmentError("explicit authorization is required for a discovered candidate")
    _identity, kind = canonicalize_target(candidate)
    if kind not in {"domain", "ip", "url"}:
        raise AuthorizedAssessmentError("candidate must be a hostname, IP, or URL")
    approved = build_target_set(
        [candidate], source=source, authorization=authorization, max_assets=1
    )
    return approved.assets[0]


def plan_checks(
    plan: AuthorizedAssessmentPlan,
    capabilities: Iterable[dict[str, Any]],
    *,
    scope: ScopeManager | None = None,
) -> list[PlannedCheck]:
    """Create an explicit per-asset test matrix; omissions are never implicit."""
    checks: list[PlannedCheck] = []
    assets = list(plan.target_set.assets)
    discovered = {item.identity: item for item in plan.discovered}
    for asset in assets:
        for capability in capabilities:
            capability_id = str(capability.get("id") or "").strip()
            if not capability_id:
                continue
            target_types = set(capability.get("target_types") or ("domain", "ip", "url"))
            if asset.kind not in target_types:
                checks.append(PlannedCheck(asset.identity, capability_id, "unsupported", "target type is not supported"))
                continue
            if scope is not None:
                match = scope.check_for_pinned_execution(asset.identity)
                if not match.allowed:
                    checks.append(PlannedCheck(asset.identity, capability_id, "blocked_by_scope", match.reason))
                    continue
            if asset.kind == "domain" and asset.identity in discovered and not discovered[asset.identity].resolved_ips:
                checks.append(PlannedCheck(asset.identity, capability_id, "blocked", "hostname did not resolve"))
                continue
            checks.append(PlannedCheck(
                asset.identity, capability_id, "planned",
                objective=str(capability.get("objective") or "authorized exposure validation"),
            ))
    plan.checks = checks
    return checks


def record_check_result(ledger: CoverageLedger, check: PlannedCheck, *, outcome: str, evidence_ref: str = "", reason: str = "") -> None:
    """Bind execution outcome to the explicit plan and coverage ledger."""
    if check.status not in {"planned", "blocked", "blocked_by_scope", "unsupported"}:
        raise AuthorizedAssessmentError(f"check is not executable: {check.status}")
    normalized = {
        "blocked": "blocked_by_scope" if check.status == "blocked_by_scope" else "failed",
        "blocked_by_scope": "blocked_by_scope",
        "unsupported": "unsupported",
    }.get(check.status, outcome)
    ledger.record(CoverageEntry(
        asset_id=check.asset_id, capability_id=check.capability_id,
        outcome=normalized, evidence_ref=evidence_ref, reason=reason or check.reason,
    ))

