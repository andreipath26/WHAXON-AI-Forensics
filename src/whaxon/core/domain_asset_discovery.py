"""Authorized domain-to-asset discovery and inventory state.

This module is intentionally an orchestration boundary, rather than a DNS
client.  DNS and OSINT providers already produce :class:`Finding` objects; the
boundary below normalizes those observations, checks every hostname against
the current authorization policy, and turns only authorized names into
inventory records.  Callers can inject a resolver/provider in tests and in the
workflow layer without making this module perform network access itself.
"""
from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, cast

from .assessment_records import Asset
from .target_identity import normalize_target


class DomainInputError(ValueError):
    """Raised when a root-domain or wildcard input is not a domain scope."""


def _canonical_domain(value: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise DomainInputError("domain input must be non-empty text")
    if value.startswith("*."):
        value = value[2:]
    host, kind = normalize_target(value.rstrip("."))
    if kind != "host" or not host:
        raise DomainInputError("domain input must be a hostname, not a URL or IP")
    return host


@dataclass(frozen=True)
class DomainScope:
    """A root domain and whether subdomains are authorized by the input."""

    root_domain: str
    include_subdomains: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "root_domain", _canonical_domain(self.root_domain))

    @classmethod
    def parse(cls, value: str) -> DomainScope:
        if not isinstance(value, str):
            raise DomainInputError("domain input must be text")
        return cls(_canonical_domain(value), include_subdomains=value.startswith("*."))

    def contains(self, hostname: str) -> bool:
        host, kind = normalize_target(hostname.rstrip("."))
        if kind != "host" or not host:
            return False
        return host == self.root_domain or (
            self.include_subdomains and host.endswith("." + self.root_domain)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_domain": self.root_domain,
            "include_subdomains": self.include_subdomains,
        }


@dataclass(frozen=True)
class AssetDiscoveryCandidate:
    """An authorized observed hostname with auditable lifecycle metadata."""

    asset_id: str
    target: str
    asset_type: str
    state: str
    first_seen: float
    last_seen: float
    provenance: dict[str, Any] = field(default_factory=dict)

    _STATES = frozenset({"active", "stale", "removed"})

    def __post_init__(self) -> None:
        if self.state not in self._STATES:
            raise ValueError("unsupported asset discovery state")
        canonical, kind = normalize_target(self.target)
        if kind != "host" or not canonical:
            raise ValueError("discovery candidate target must be a hostname")
        if not self.asset_id.strip() or not self.asset_type.strip():
            raise ValueError("asset_id and asset_type are required")
        if not isinstance(self.provenance, dict):
            raise TypeError("asset provenance must be an object")
        object.__setattr__(self, "target", canonical)

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "target": self.target,
            "asset_type": self.asset_type,
            "state": self.state,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "provenance": dict(self.provenance),
        }


@dataclass(frozen=True)
class DiscoveryResult:
    domain: DomainScope
    assets: tuple[AssetDiscoveryCandidate, ...]
    rejected: tuple[dict[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain.to_dict(),
            "assets": [asset.to_dict() for asset in self.assets],
            "rejected": [dict(item) for item in self.rejected],
        }


def _observed_host(finding: object) -> str | None:
    if not isinstance(finding, Mapping):
        data = getattr(finding, "data", None)
        kind = getattr(finding, "kind", "")
    else:
        data = finding.get("data")
        kind = finding.get("kind", "")
    if not isinstance(data, Mapping):
        return None
    # theHarvester uses host; dnsrecon uses name.  Keep the mapping narrow so
    # arbitrary strings in unrelated findings do not become assets.
    if kind in {"hostname", "subdomain", "dns_a", "dns_aaaa", "dns_ns", "dns_soa", "dns_txt"}:
        value = data.get("host") or data.get("name")
        if isinstance(value, str):
            return value
    return None


def _finding_provenance(finding: object) -> dict[str, Any]:
    if isinstance(finding, Mapping):
        source = finding.get("source", "unknown")
        raw = finding.get("raw_line", "")
        data = finding.get("data", {})
    else:
        source = getattr(finding, "source", "unknown")
        raw = getattr(finding, "raw_line", "")
        data = getattr(finding, "data", {})
    source = str(source)
    record_id = data.get("source_record_id") if isinstance(data, Mapping) else None
    if not isinstance(record_id, str) or not record_id:
        record_id = hashlib.sha256(f"{source}\0{raw}".encode()).hexdigest()
    return {"source": source, "source_record_ids": [record_id]}


def _authorize(authorize: object, target: str) -> tuple[bool, str]:
    candidate: object = (
        authorize if callable(authorize) else getattr(authorize, "check", None)
    )
    if not callable(candidate):
        raise TypeError("authorize must be a callable or scope manager")
    checker = cast(Callable[[str], object], candidate)
    decision = checker(target)
    allowed = bool(getattr(decision, "allowed", decision))
    rule = str(getattr(decision, "matched_rule", ""))
    return allowed, rule


def discover_domain_assets(
    domain_input: str,
    findings: Iterable[object],
    *,
    authorize: object,
    observed_at: float | None = None,
    source_id: str = "dns-subdomain-discovery",
) -> DiscoveryResult:
    """Convert DNS/subdomain findings into authorized asset candidates.

    The root is always considered as a candidate.  A discovered hostname must
    be beneath the requested root and pass the live authorization callback;
    out-of-scope observations are returned in ``rejected`` for auditability,
    never as inventory assets.
    """
    domain = DomainScope.parse(domain_input)
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id is required")
    now = time.time() if observed_at is None else float(observed_at)
    observations: list[tuple[str, dict[str, Any]]] = [(domain.root_domain, {
        "source": "operator_domain_input", "source_record_ids": [f"domain:{domain.root_domain}"],
    })]
    for finding in findings:
        host = _observed_host(finding)
        if host is None:
            continue
        canonical, kind = normalize_target(host.rstrip("."))
        if kind != "host" or not canonical or not domain.contains(canonical):
            continue
        observations.append((canonical, _finding_provenance(finding)))

    grouped: dict[str, dict[str, Any]] = {}
    for host, provenance in observations:
        entry = grouped.setdefault(host, {"source_record_ids": [], "sources": []})
        entry["source_record_ids"].extend(provenance["source_record_ids"])
        entry["sources"].append(provenance["source"])

    assets: list[AssetDiscoveryCandidate] = []
    rejected: list[dict[str, str]] = []
    for host in sorted(grouped):
        allowed, matched_rule = _authorize(authorize, host)
        if not allowed:
            rejected.append({"target": host, "reason": "authorization denied"})
            continue
        source_records = sorted(set(grouped[host]["source_record_ids"]))
        sources = sorted(set(grouped[host]["sources"]))
        asset_id = "domain-asset-" + hashlib.sha256(host.encode()).hexdigest()[:24]
        assets.append(AssetDiscoveryCandidate(
            asset_id=asset_id, target=host, asset_type="domain_host", state="active",
            first_seen=now, last_seen=now,
            provenance={
                "discovery_source": source_id, "sources": sources,
                "source_record_ids": source_records, "authorization_rule": matched_rule,
                "root_domain": domain.root_domain,
            },
        ))
    return DiscoveryResult(domain, tuple(assets), tuple(rejected))


def merge_inventory(
    previous: Iterable[AssetDiscoveryCandidate],
    current: DiscoveryResult,
    *,
    observed_at: float | None = None,
) -> tuple[AssetDiscoveryCandidate, ...]:
    """Apply a discovery result and mark previously unseen names as stale."""
    now = time.time() if observed_at is None else float(observed_at)
    incoming = {item.target: item for item in current.assets}
    merged: dict[str, AssetDiscoveryCandidate] = {}
    for item in previous:
        replacement = incoming.pop(item.target, None)
        if replacement is None:
            merged[item.target] = AssetDiscoveryCandidate(
                item.asset_id, item.target, item.asset_type, "stale",
                item.first_seen, now, item.provenance,
            )
            continue
        old_ids = item.provenance.get("source_record_ids", [])
        new_ids = replacement.provenance.get("source_record_ids", [])
        provenance = dict(replacement.provenance)
        provenance["source_record_ids"] = sorted(set(old_ids) | set(new_ids))
        merged[item.target] = AssetDiscoveryCandidate(
            replacement.asset_id, replacement.target, replacement.asset_type, "active",
            item.first_seen, now, provenance,
        )
    for target, item in incoming.items():
        merged[target] = item
    return tuple(merged[key] for key in sorted(merged))


def candidates_to_assets(
    candidates: Iterable[AssetDiscoveryCandidate], *, organization_id: str, assessment_id: str,
) -> list[Asset]:
    """Create typed assets for the existing assessment inventory store."""
    return [Asset(
        item.asset_id, organization_id, assessment_id, item.target,
        asset_type=item.asset_type, display_name=item.target,
    ) for item in candidates if item.state == "active"]


@dataclass
class DomainAssetInventory:
    """Mutable inventory facade for repeated domain discovery snapshots."""

    domain: DomainScope
    candidates: tuple[AssetDiscoveryCandidate, ...] = ()

    @classmethod
    def empty(cls, domain_input: str) -> DomainAssetInventory:
        return cls(DomainScope.parse(domain_input))

    def apply(self, result: DiscoveryResult, *, observed_at: float | None = None) -> DiscoveryResult:
        if result.domain != self.domain:
            raise ValueError("discovery result belongs to a different domain")
        self.candidates = merge_inventory(self.candidates, result, observed_at=observed_at)
        return DiscoveryResult(result.domain, self.candidates, result.rejected)

    def active_assets(self, *, organization_id: str, assessment_id: str) -> list[Asset]:
        return candidates_to_assets(
            self.candidates, organization_id=organization_id, assessment_id=assessment_id,
        )

    def sync(
        self, store: object, *, organization_id: str, assessment_id: str, principal_id: str,
        source_id: str = "dns-subdomain-discovery", source_version: str = "1",
    ) -> dict[str, Any]:
        sync = getattr(store, "sync_inventory_snapshot", None)
        if not callable(sync):
            raise TypeError("store must provide sync_inventory_snapshot")
        return sync(
            assessment_id, source_id, source_version,
            self.active_assets(organization_id=organization_id, assessment_id=assessment_id),
            principal_id, complete=True,
            source_metadata={"domain": self.domain.to_dict(), "candidate_count": len(self.candidates)},
        )


# Small aliases make the boundary convenient for provider integrations.
parse_domain_input = DomainScope.parse
discover_assets = discover_domain_assets

