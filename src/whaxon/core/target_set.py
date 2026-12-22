"""Bounded, canonical multi-target sets.

This module is deliberately a data contract, not a discovery service.  Inputs
are canonicalized locally and deduplicated; CIDR inputs remain CIDR assets and
are never expanded into addresses.  Scope checks and network execution remain
separate authorization boundaries.
"""
from __future__ import annotations

import ipaddress
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .target_identity import normalize_target

_KINDS = frozenset({"domain", "ip", "url", "cidr"})


class TargetSetError(ValueError):
    """Raised when a target-set contract cannot be constructed safely."""


@dataclass(frozen=True, order=True)
class TargetProvenance:
    """Human-readable source and authorization binding for an asset."""

    source: str
    authorization: str

    def __post_init__(self) -> None:
        for field in (self.source, self.authorization):
            if not isinstance(field, str) or not field.strip():
                raise TargetSetError("target provenance requires source and authorization")
            if any(ord(char) < 32 or ord(char) == 127 for char in field):
                raise TargetSetError("target provenance contains a control character")

    def to_dict(self) -> dict[str, str]:
        return {"source": self.source.strip(), "authorization": self.authorization.strip()}


@dataclass(frozen=True)
class TargetAsset:
    """One canonical target, retaining every raw spelling and provenance."""

    identity: str
    kind: str
    raw_inputs: tuple[str, ...]
    provenance: tuple[TargetProvenance, ...]

    def __post_init__(self) -> None:
        if self.kind not in _KINDS or not self.identity or not self.raw_inputs:
            raise TargetSetError("invalid canonical target asset")

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "kind": self.kind,
            "raw_inputs": list(self.raw_inputs),
            "provenance": [item.to_dict() for item in self.provenance],
        }


@dataclass(frozen=True)
class ExcludedTarget:
    """An explicit exclusion retained for auditability, even when it removes no asset."""

    identity: str
    kind: str
    raw_input: str
    provenance: TargetProvenance

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "kind": self.kind,
            "raw_input": self.raw_input,
            "provenance": self.provenance.to_dict(),
        }


@dataclass(frozen=True)
class TargetSet:
    """Immutable bounded target-set contract.

    ``assets`` and ``exclusions`` are sorted by kind and identity, making the
    serialized representation reproducible.  ``discovery_expanded`` is always
    false by construction; callers must submit any newly discovered asset as a
    new, explicitly authorized target-set input.
    """

    assets: tuple[TargetAsset, ...]
    exclusions: tuple[ExcludedTarget, ...]
    max_assets: int
    discovery_expanded: bool = False

    def __post_init__(self) -> None:
        if self.discovery_expanded:
            raise TargetSetError("discovery-driven target-set expansion is forbidden")
        if not isinstance(self.max_assets, int) or isinstance(self.max_assets, bool) or self.max_assets < 1:
            raise TargetSetError("max_assets must be a positive integer")
        if len(self.assets) > self.max_assets:
            raise TargetSetError("target set exceeds max_assets")

    @property
    def identities(self) -> tuple[str, ...]:
        return tuple(asset.identity for asset in self.assets)

    def to_dict(self) -> dict[str, Any]:
        return {
            "assets": [asset.to_dict() for asset in self.assets],
            "exclusions": [item.to_dict() for item in self.exclusions],
            "max_assets": self.max_assets,
            "discovery_expanded": False,
        }

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _clean_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TargetSetError(f"{field} must be a non-empty string")
    value = value.strip()
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise TargetSetError(f"{field} contains a control character")
    return value


def _canonical_url(raw: str, host: str) -> str:
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    try:
        port = parsed.port
    except ValueError as exc:
        raise TargetSetError("URL contains an invalid port") from exc
    if port is not None and not 1 <= port <= 65535:
        raise TargetSetError("URL port is outside 1..65535")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        authority_host = host
    else:
        authority_host = f"[{address.compressed}]" if address.version == 6 else address.compressed
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    authority = authority_host if port is None or default_port else f"{authority_host}:{port}"
    path = parsed.path or "/"
    return urlunsplit((scheme, authority, path, parsed.query, ""))


def canonicalize_target(raw: Any) -> tuple[str, str]:
    """Return ``(canonical_identity, kind)`` without DNS or discovery."""
    value = _clean_text(raw, "target")
    if "/" in value and "://" not in value:
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError:
            pass
        else:
            return network.compressed, "cidr"
    identity, parsed_kind = normalize_target(value)
    if not identity or parsed_kind not in {"host", "ip", "url"}:
        raise TargetSetError(f"unsupported or malformed target: {value!r}")
    if parsed_kind == "url":
        return _canonical_url(value, identity), "url"
    return identity, "domain" if parsed_kind == "host" else "ip"


def _entry(value: Any, *, default: TargetProvenance | None, field: str) -> tuple[str, TargetProvenance]:
    if isinstance(value, str):
        if default is None:
            raise TargetSetError(f"{field} string requires explicit provenance")
        return value, default
    if not isinstance(value, Mapping):
        raise TargetSetError(f"{field} entries must be strings or objects")
    raw = value.get("target", value.get("value"))
    raw = _clean_text(raw, f"{field}.target")
    source = value.get("source", default.source if default else None)
    authorization = value.get("authorization", default.authorization if default else None)
    return raw, TargetProvenance(source=_clean_text(source, f"{field}.source"), authorization=_clean_text(authorization, f"{field}.authorization"))


def build_target_set(
    targets: Iterable[Any],
    exclusions: Iterable[Any] = (),
    *,
    source: str | None = None,
    authorization: str | None = None,
    max_assets: int = 256,
) -> TargetSet:
    """Build a deterministic target set from explicit, already-known inputs.

    Strings use the supplied ``source`` and ``authorization``.  Object entries
    may override those fields.  No resolver, scanner, wildcard expansion, or
    CIDR enumeration is performed.
    """
    if isinstance(max_assets, bool) or not isinstance(max_assets, int) or max_assets < 1:
        raise TargetSetError("max_assets must be a positive integer")
    default = None
    if source is not None or authorization is not None:
        default = TargetProvenance(
            source=_clean_text(source, "source"),
            authorization=_clean_text(authorization, "authorization"),
        )

    excluded: list[ExcludedTarget] = []
    excluded_keys: set[tuple[str, str]] = set()
    for item in exclusions:
        raw, provenance = _entry(item, default=default, field="exclusion")
        identity, kind = canonicalize_target(raw)
        key = (kind, identity)
        if key in excluded_keys:
            continue
        excluded_keys.add(key)
        excluded.append(ExcludedTarget(identity, kind, raw, provenance))

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for item in targets:
        raw, provenance = _entry(item, default=default, field="target")
        identity, kind = canonicalize_target(raw)
        key = (kind, identity)
        if key in excluded_keys:
            continue
        current = grouped.setdefault(key, {"raw_inputs": set(), "provenance": set()})
        current["raw_inputs"].add(raw)
        current["provenance"].add(provenance)
        if len(grouped) > max_assets:
            raise TargetSetError("target set exceeds max_assets")

    assets = tuple(
        TargetAsset(
            identity=identity,
            kind=kind,
            raw_inputs=tuple(sorted(data["raw_inputs"])),
            provenance=tuple(sorted(data["provenance"])),
        )
        for (kind, identity), data in sorted(grouped.items())
    )
    exclusions_out = tuple(sorted(excluded, key=lambda item: (item.kind, item.identity)))
    return TargetSet(assets=assets, exclusions=exclusions_out, max_assets=max_assets)


__all__ = [
    "ExcludedTarget",
    "TargetAsset",
    "TargetProvenance",
    "TargetSet",
    "TargetSetError",
    "build_target_set",
    "canonicalize_target",
]
