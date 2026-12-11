"""Differential session analysis for IDOR / BOLA / authz violations (§26.2.1).

Pairs two authenticated (or authenticated vs. unauthenticated) HTTP capture
sessions (Principal A and Principal B), aligns requests by logical key
(method + normalized path), and deterministically classifies authorization
anomalies without fuzzing or brute-forcing.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from whaxon.core.findings import Finding
from whaxon.core.program_policy import PolicyError, load_policy

DIFF_CLASSIFICATIONS = (
    "cross_owner_read",
    "cross_owner_write",
    "unauthenticated_success",
    "lower_privilege_success",
    "precondition_violation",
    "no_violation",
    "inconclusive",
)

_ID_SEGMENT_RE = re.compile(
    r"^(?:\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,})$",
    re.IGNORECASE,
)
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_AUTH_DENY_STATUSES = frozenset({401, 403, 404})
_SUCCESS_STATUSES = frozenset({200, 201, 202, 204})


@dataclass(frozen=True)
class RequestPair:
    request_pair_id: str
    logical_key: str
    a_request: dict[str, Any]
    b_request: dict[str, Any]
    created_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SessionPair:
    pair_id: str
    a_session_id: str
    b_session_id: str
    target_host: str
    program_slug: str
    a_principal: str = "principal_a"
    b_principal: str = "principal_b"
    created_at: float = field(default_factory=time.time)
    requests: tuple[RequestPair, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "pair_id": self.pair_id,
            "a_session_id": self.a_session_id,
            "b_session_id": self.b_session_id,
            "target_host": self.target_host,
            "program_slug": self.program_slug,
            "a_principal": self.a_principal,
            "b_principal": self.b_principal,
            "created_at": self.created_at,
            "requests": [item.to_dict() for item in self.requests],
        }


@dataclass(frozen=True)
class DiffResult:
    request_pair_id: str
    logical_key: str
    classification: str
    severity: str
    evidence: dict[str, Any]
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_path(raw_path: str) -> str:
    path = (raw_path or "/").split("?", 1)[0]
    parts = [seg for seg in path.split("/") if seg]
    normalized = ["{id}" if _ID_SEGMENT_RE.match(seg) else seg for seg in parts]
    return "/" + "/".join(normalized)


def _logical_key(req: dict[str, Any]) -> str:
    method = str(req.get("method") or "GET").upper()
    path = str(req.get("path") or "")
    if not path and req.get("url"):
        path = urlsplit(str(req["url"])).path or "/"
    return f"{method} {_normalize_path(path)}"


def _body_digest(req: dict[str, Any]) -> str:
    if req.get("response_body_hash"):
        return str(req["response_body_hash"])
    body = str(req.get("response_body") or "")
    return hashlib.sha256(body.encode("utf-8", errors="replace")).hexdigest()


def _entries_from_har_dict(
    har_data: dict[str, Any], *, session_id: str, principal: str,
) -> list[dict[str, Any]]:
    from whaxon.adapters.har import HarAdapter

    entries = (har_data.get("log") or {}).get("entries") or []
    adapter = HarAdapter()
    out: list[dict[str, Any]] = []
    for entry in entries:
        finding = adapter._parse_entry(
            entry, {"session_id": session_id, "principal": principal},
        )
        if finding is not None and isinstance(finding.data, dict):
            out.append(dict(finding.data))
    return out


def _entries_from_har_file(
    path: str | Path, *, session_id: str, principal: str,
) -> list[dict[str, Any]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"HAR file must be a JSON object: {path}")
    return _entries_from_har_dict(raw, session_id=session_id, principal=principal)


def _pairs_dir(data_dir: str | Path) -> Path:
    return Path(data_dir) / "bounty" / "pairs"


def create_session_pair(
    data_dir: str | Path,
    *,
    program_slug: str,
    a_entries: list[dict[str, Any]],
    b_entries: list[dict[str, Any]],
    a_session_id: str = "session-a",
    b_session_id: str = "session-b",
    a_principal: str = "principal_a",
    b_principal: str = "principal_b",
    pair_id: str | None = None,
    target_host: str | None = None,
) -> SessionPair:
    """Validate against program policy, align requests by logical key, and persist."""
    policy = load_policy(data_dir, program_slug)
    hosts = {
        str(item.get("host") or "").lower()
        for item in (*a_entries, *b_entries)
        if item.get("host")
    }
    resolved_host = (target_host or (sorted(hosts)[0] if hosts else "")).strip().lower()
    if not resolved_host:
        raise PolicyError("cannot pair sessions without a target host")
    if not policy.matches(resolved_host):
        raise PolicyError(
            f"target host '{resolved_host}' is outside program policy '{program_slug}'"
        )

    b_by_key: dict[str, list[dict[str, Any]]] = {}
    for item in b_entries:
        b_by_key.setdefault(_logical_key(item), []).append(item)

    now = time.time()
    paired: list[RequestPair] = []
    for idx, a_req in enumerate(a_entries, 1):
        key = _logical_key(a_req)
        candidates = b_by_key.get(key) or []
        if not candidates:
            continue
        b_req = candidates.pop(0)
        paired.append(
            RequestPair(
                request_pair_id=f"rp-{idx}",
                logical_key=key,
                a_request=a_req,
                b_request=b_req,
                created_at=now,
            )
        )

    pid = pair_id or f"pair-{uuid.uuid4().hex[:10]}"
    session_pair = SessionPair(
        pair_id=pid,
        a_session_id=a_session_id,
        b_session_id=b_session_id,
        target_host=resolved_host,
        program_slug=program_slug,
        a_principal=a_principal,
        b_principal=b_principal,
        created_at=now,
        requests=tuple(paired),
    )
    out_path = _pairs_dir(data_dir) / f"{pid}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(session_pair.to_dict(), indent=2), encoding="utf-8")
    return session_pair


def create_session_pair_from_har(
    data_dir: str | Path,
    *,
    program_slug: str,
    har_a: str | Path | dict[str, Any],
    har_b: str | Path | dict[str, Any],
    a_session_id: str = "session-a",
    b_session_id: str = "session-b",
    a_principal: str = "principal_a",
    b_principal: str = "principal_b",
    pair_id: str | None = None,
) -> SessionPair:
    """Load two HAR files or dicts and create a persisted SessionPair."""
    a_entries = (
        _entries_from_har_dict(har_a, session_id=a_session_id, principal=a_principal)
        if isinstance(har_a, dict)
        else _entries_from_har_file(har_a, session_id=a_session_id, principal=a_principal)
    )
    b_entries = (
        _entries_from_har_dict(har_b, session_id=b_session_id, principal=b_principal)
        if isinstance(har_b, dict)
        else _entries_from_har_file(har_b, session_id=b_session_id, principal=b_principal)
    )
    return create_session_pair(
        data_dir,
        program_slug=program_slug,
        a_entries=a_entries,
        b_entries=b_entries,
        a_session_id=a_session_id,
        b_session_id=b_session_id,
        a_principal=a_principal,
        b_principal=b_principal,
        pair_id=pair_id,
    )


def load_session_pair(data_dir: str | Path, pair_id: str) -> SessionPair:
    """Load a persisted SessionPair by ID."""
    path = _pairs_dir(data_dir) / f"{pair_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"unknown session pair: {pair_id}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    reqs = tuple(
        RequestPair(
            request_pair_id=str(item["request_pair_id"]),
            logical_key=str(item["logical_key"]),
            a_request=dict(item["a_request"]),
            b_request=dict(item["b_request"]),
            created_at=float(item.get("created_at", 0.0)),
        )
        for item in raw.get("requests") or []
    )
    return SessionPair(
        pair_id=str(raw["pair_id"]),
        a_session_id=str(raw["a_session_id"]),
        b_session_id=str(raw["b_session_id"]),
        target_host=str(raw["target_host"]),
        program_slug=str(raw["program_slug"]),
        a_principal=str(raw.get("a_principal") or "principal_a"),
        b_principal=str(raw.get("b_principal") or "principal_b"),
        created_at=float(raw.get("created_at", 0.0)),
        requests=reqs,
    )


def _classify_pair(
    rp: RequestPair,
    *,
    a_principal: str,
    b_principal: str,
) -> DiffResult:
    a = rp.a_request
    b = rp.b_request
    method = str(a.get("method") or "GET").upper()
    a_status = a.get("status")
    b_status = b.get("status")
    a_hash = _body_digest(a)
    b_hash = _body_digest(b)
    a_unauth = a_principal.lower() in {"anon", "anonymous", "unauthenticated"}
    b_unauth = b_principal.lower() in {"anon", "anonymous", "unauthenticated"}

    evidence = {
        "logical_key": rp.logical_key,
        "a": {
            "principal": a_principal,
            "url": a.get("url"),
            "method": method,
            "status": a_status,
            "response_body_hash": a_hash,
        },
        "b": {
            "principal": b_principal,
            "url": b.get("url"),
            "method": method,
            "status": b_status,
            "response_body_hash": b_hash,
        },
    }

    if b_unauth and a_status in _SUCCESS_STATUSES and b_status in _SUCCESS_STATUSES and a_hash == b_hash:
        return DiffResult(
            request_pair_id=rp.request_pair_id,
            logical_key=rp.logical_key,
            classification="unauthenticated_success",
            severity="high",
            evidence=evidence,
            rationale=(
                f"Unauthenticated principal ({b_principal}) received HTTP {b_status} "
                f"with identical body digest to authenticated principal ({a_principal})."
            ),
        )
    if a_unauth and b_status in _SUCCESS_STATUSES and a_status in _SUCCESS_STATUSES and a_hash == b_hash:
        return DiffResult(
            request_pair_id=rp.request_pair_id,
            logical_key=rp.logical_key,
            classification="unauthenticated_success",
            severity="high",
            evidence=evidence,
            rationale=(
                f"Unauthenticated principal ({a_principal}) received HTTP {a_status} "
                f"with identical body digest to authenticated principal ({b_principal})."
            ),
        )

    # Principal B is the non-owner / lower-privilege caller replaying Principal A's URL,
    # or vice-versa when one is denied and the other succeeds.
    if b_status in _SUCCESS_STATUSES and a_status in _SUCCESS_STATUSES and a_hash == b_hash:
        if method in _STATE_CHANGING_METHODS:
            classification = (
                "lower_privilege_success"
                if "low" in b_principal.lower() or "user" in b_principal.lower()
                else "cross_owner_write"
            )
            return DiffResult(
                request_pair_id=rp.request_pair_id,
                logical_key=rp.logical_key,
                classification=classification,
                severity="high",
                evidence=evidence,
                rationale=(
                    f"Both {a_principal} and {b_principal} succeeded (HTTP {a_status}/{b_status}) "
                    f"on state-changing {rp.logical_key} with identical response digest."
                ),
            )
        return DiffResult(
            request_pair_id=rp.request_pair_id,
            logical_key=rp.logical_key,
            classification="cross_owner_read",
            severity="high",
            evidence=evidence,
            rationale=(
                f"{b_principal} received HTTP {b_status} with identical response digest "
                f"to {a_principal} on {rp.logical_key} (possible IDOR / BOLA)."
            ),
        )

    if a_status in _SUCCESS_STATUSES and b_status in _AUTH_DENY_STATUSES:
        return DiffResult(
            request_pair_id=rp.request_pair_id,
            logical_key=rp.logical_key,
            classification="no_violation",
            severity="info",
            evidence=evidence,
            rationale=f"Access control enforced: {a_principal} got {a_status}, {b_principal} got {b_status}.",
        )

    if b_status in _SUCCESS_STATUSES and a_status in _AUTH_DENY_STATUSES:
        classification = "cross_owner_write" if method in _STATE_CHANGING_METHODS else "cross_owner_read"
        return DiffResult(
            request_pair_id=rp.request_pair_id,
            logical_key=rp.logical_key,
            classification=classification,
            severity="high",
            evidence=evidence,
            rationale=(
                f"{b_principal} succeeded (HTTP {b_status}) where {a_principal} was denied "
                f"(HTTP {a_status}) on {rp.logical_key}."
            ),
        )

    return DiffResult(
        request_pair_id=rp.request_pair_id,
        logical_key=rp.logical_key,
        classification="inconclusive",
        severity="info",
        evidence=evidence,
        rationale=(
            f"Statuses {a_status} vs {b_status} on {rp.logical_key} require manual verification."
        ),
    )


def diff_session_pair(session_pair: SessionPair) -> list[DiffResult]:
    """Deterministically classify every RequestPair in a SessionPair."""
    return [
        _classify_pair(
            rp,
            a_principal=session_pair.a_principal,
            b_principal=session_pair.b_principal,
        )
        for rp in session_pair.requests
    ]


def findings_from_diff_results(
    results: list[DiffResult], *, source: str = "bounty-diff",
) -> list[Finding]:
    """Emit structured Finding objects only for actionable authorization violations."""
    findings: list[Finding] = []
    for res in results:
        if res.classification in {"no_violation", "inconclusive"}:
            continue
        findings.append(
            Finding(
                kind=res.classification,
                severity=res.severity,
                source=source,
                data={
                    "request_pair_id": res.request_pair_id,
                    "logical_key": res.logical_key,
                    "classification": res.classification,
                    "evidence": res.evidence,
                },
                raw_line=f"{res.classification}: {res.logical_key} ({res.rationale})",
                impact=res.rationale,
            )
        )
    return findings
