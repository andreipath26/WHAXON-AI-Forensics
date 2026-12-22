"""Bounded, read-only Metasploit/Armitage capability contracts.

This module normalizes already-produced RPC or adapter data.  It does not
connect to Metasploit, invoke a module, create a job/session/route, or grant
permission to do any of those things.  In particular, readiness is inventory
metadata and is deliberately independent from authorization.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from typing import Any

ENTITY_KINDS = ("modules", "options", "payloads", "jobs", "sessions", "routes", "pivots")
READINESS_LEVELS = ("unknown", "registered", "installed", "smoke_tested", "lab_validated", "end_to_end_verified", "blocked")
DEFAULT_LIMIT = 200
MAX_LIMIT = 2_000
MAX_TEXT = 512
MAX_FIELDS = 64
MAX_DEPTH = 4
_SECRET = re.compile(r"(?:pass(?:word)?|secret|token|credential|cookie|authorization|api[_-]?key|private[_-]?key)", re.I)


def _text(value: Any, limit: int = MAX_TEXT) -> str:
    return str(value)[:limit]


def _safe(value: Any, *, depth: int = 0) -> Any:
    """Copy untrusted metadata with finite depth, size and secret redaction."""
    if depth > MAX_DEPTH:
        return "[depth-limited]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, (list, tuple, set)):
        return [_safe(item, depth=depth + 1) for item in list(value)[:MAX_FIELDS]]
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in list(value.items())[:MAX_FIELDS]:
            if not isinstance(key, (str, int)):
                continue
            safe_key = _text(key, 128)
            if _SECRET.search(safe_key):
                result[safe_key] = "[redacted]"
            else:
                result[safe_key] = _safe(item, depth=depth + 1)
        return result
    return _text(value)


def _collection(raw: Any) -> list[tuple[str | None, Any]]:
    if isinstance(raw, Mapping):
        return [(str(key), value) for key, value in list(raw.items())[:MAX_LIMIT]]
    if isinstance(raw, (list, tuple)):
        return [(None, value) for value in list(raw)[:MAX_LIMIT]]
    return []


def _identity(kind: str, supplied: str | None, item: Any, index: int) -> str:
    if supplied and supplied.strip():
        return _text(supplied.strip(), 160)
    if isinstance(item, Mapping):
        for key in ("id", "uuid", "name", "fullname", "path", "session_id", "job_id"):
            value = item.get(key)
            if isinstance(value, (str, int)) and str(value).strip():
                return _text(str(value).strip(), 160)
    digest = hashlib.sha256(f"{kind}:{index}:{_safe(item)!r}".encode()).hexdigest()[:16]
    return f"{kind[:-1]}:{digest}"


def _normalize_entity(kind: str, raw: Any, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, (supplied_id, value) in enumerate(_collection(raw)[:limit]):
        if not isinstance(value, Mapping):
            value = {"value": _safe(value)}
        data = _safe(value)
        assert isinstance(data, dict)
        row_id = _identity(kind, supplied_id, value, index)
        # Keep identity fields in the envelope, rather than trusting a nested
        # value to define the entity kind or authorization state.
        rows.append({"id": row_id, "kind": kind[:-1], "data": data})
    return rows


def normalize_inventory(raw: Mapping[str, Any] | None, *, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """Return a deterministic bounded inventory for the seven MSF surfaces.

    Missing or malformed collections become empty collections.  This is an
    inventory contract, not evidence that a surface is available or active.
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise TypeError("Metasploit inventory must be a mapping")
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    entities = {kind: _normalize_entity(kind, raw.get(kind), limit) for kind in ENTITY_KINDS}
    return {
        "schema_version": "metasploit-contract.v1",
        "provider": "metasploit",
        "inventory_only": True,
        "entities": entities,
        "counts": {kind: len(entities[kind]) for kind in ENTITY_KINDS},
    }


def capability_inventory(
    raw: Mapping[str, Any] | None = None,
    *,
    readiness: str = "registered",
    readiness_basis: str = "static_contract_only",
    authorization_granted: bool = False,
    authorization_basis: str = "no_dispatch_authorization_present",
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Build capability rows while keeping readiness and authorization separate."""
    if readiness not in READINESS_LEVELS:
        raise ValueError("unsupported readiness level")
    if type(authorization_granted) is not bool:
        raise TypeError("authorization_granted must be a boolean")
    if not isinstance(readiness_basis, str) or not readiness_basis.strip():
        raise ValueError("readiness_basis must be non-empty text")
    if not isinstance(authorization_basis, str) or not authorization_basis.strip():
        raise ValueError("authorization_basis must be non-empty text")
    inventory = normalize_inventory(raw, limit=limit)
    rows = []
    for kind in ENTITY_KINDS:
        rows.append({
            "capability_id": f"metasploit.{kind}",
            "provider_id": "metasploit",
            "entity": kind,
            "readiness": readiness,
            "readiness_basis": _text(readiness_basis),
            "authorization_required": True,
            "authorization_granted": authorization_granted,
            "authorization_basis": _text(authorization_basis),
            "inventory_only": True,
            "count": inventory["counts"][kind],
        })
    return rows


def build_contract(raw: Mapping[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Return the complete normalized inventory plus its capability rows."""
    inventory = normalize_inventory(raw, limit=kwargs.get("limit", DEFAULT_LIMIT))
    inventory["capabilities"] = capability_inventory(raw, **kwargs)
    inventory["readiness"] = {
        "status": kwargs.get("readiness", "registered"),
        "basis": _text(kwargs.get("readiness_basis", "static_contract_only")),
    }
    inventory["authorization"] = {
        "required": True,
        "granted": kwargs.get("authorization_granted", False),
        "basis": _text(kwargs.get("authorization_basis", "no_dispatch_authorization_present")),
    }
    return inventory


# Explicit aliases make the contract convenient for callers that use the
# vocabulary of the existing read-only msf_inventory facade.
normalize_metasploit_inventory = normalize_inventory
metasploit_capability_inventory = capability_inventory
