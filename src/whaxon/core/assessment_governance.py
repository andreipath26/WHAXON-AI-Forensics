"""P1 governance and BBOT execution boundaries.

This module supplies the missing admission seam for assessment-owned execution:
external identity assertions are bound to an organization, assessment lifecycle
transitions are explicit, and BBOT execution is planned/started only after
approval and current scope checks.  It intentionally does not mark evidence
accepted; host/network qualification remains a separate release requirement.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import time
from dataclasses import dataclass
from typing import Any, Callable

from .bbot_adapter import parse_bbot_jsonl
from .target_identity import normalize_target

IDENTITY_SCHEMA_VERSION = "whaxon.external-identity.v1"
REQUEST_SCHEMA_VERSION = "whaxon.assessment-execution-request.v1"

_LIFECYCLE_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "cancelled"}),
    "active": frozenset({"paused", "completed", "cancelled"}),
    "paused": frozenset({"active", "cancelled"}),
    "completed": frozenset({"archived"}),
    "cancelled": frozenset({"archived"}),
    "archived": frozenset(),
}
_EXECUTION_ROLES = frozenset({"owner", "admin", "member"})


def _required_text(value: object, label: str, *, max_length: int = 256) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > max_length
        or any(ord(char) < 33 or ord(char) == 127 for char in value)
    ):
        raise ValueError(f"{label} must be a non-empty printable string")
    return value


def _finite_timestamp(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a timestamp")
    result = float(value)
    if result < 0 or result != result or result in {float("inf"), float("-inf")}:
        raise ValueError(f"{label} must be a finite non-negative timestamp")
    return result


def _claims_digest(claims: dict[str, Any]) -> str:
    encoded = json.dumps(claims, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ExternalIdentityAssertion:
    """An authenticated external subject bound to one WHAXON organization."""

    issuer: str
    audience: str
    subject: str
    organization_id: str
    claims_digest: str
    issued_at: float
    expires_at: float | None = None
    active: bool = True
    schema_version: str = IDENTITY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for value, label in (
            (self.issuer, "issuer"),
            (self.audience, "audience"),
            (self.subject, "subject"),
            (self.organization_id, "organization id"),
        ):
            _required_text(value, label)
        if len(self.claims_digest) != 64 or any(
            char not in "0123456789abcdef" for char in self.claims_digest
        ):
            raise ValueError("claims_digest must be a lowercase SHA-256 digest")
        _finite_timestamp(self.issued_at, "issued_at")
        if self.expires_at is not None:
            _finite_timestamp(self.expires_at, "expires_at")
            if self.expires_at <= self.issued_at:
                raise ValueError("expires_at must be later than issued_at")
        if not isinstance(self.active, bool):
            raise TypeError("active must be boolean")

    @classmethod
    def from_claims(
        cls,
        *,
        issuer: str,
        audience: str,
        subject: str,
        organization_id: str,
        claims: dict[str, Any],
        issued_at: float,
        expires_at: float | None = None,
    ) -> "ExternalIdentityAssertion":
        if not isinstance(claims, dict) or not claims:
            raise ValueError("claims must be a non-empty object")
        return cls(
            issuer=issuer,
            audience=audience,
            subject=subject,
            organization_id=organization_id,
            claims_digest=_claims_digest(claims),
            issued_at=issued_at,
            expires_at=expires_at,
        )

    def validate(
        self,
        *,
        expected_issuer: str,
        expected_audience: str,
        now: float | None = None,
    ) -> None:
        if not self.active:
            raise PermissionError("external identity assertion is inactive")
        if self.issuer != _required_text(expected_issuer, "expected issuer"):
            raise PermissionError("external identity issuer mismatch")
        if self.audience != _required_text(expected_audience, "expected audience"):
            raise PermissionError("external identity audience mismatch")
        current = time.time() if now is None else _finite_timestamp(now, "now")
        if self.expires_at is not None and current >= self.expires_at:
            raise PermissionError("external identity assertion expired")
        if self.issued_at > current + 30:
            raise PermissionError("external identity assertion is from the future")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "issuer": self.issuer,
            "audience": self.audience,
            "subject": self.subject,
            "organization_id": self.organization_id,
            "claims_digest": self.claims_digest,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "active": self.active,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ExternalIdentityAssertion":
        if not isinstance(value, dict) or value.get("schema_version") != IDENTITY_SCHEMA_VERSION:
            raise ValueError("unsupported external identity assertion schema")
        allowed = {
            "schema_version", "issuer", "audience", "subject", "organization_id",
            "claims_digest", "issued_at", "expires_at", "active",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown external identity fields: {sorted(unknown)}")
        return cls(
            issuer=value["issuer"],
            audience=value["audience"],
            subject=value["subject"],
            organization_id=value["organization_id"],
            claims_digest=value["claims_digest"],
            issued_at=value["issued_at"],
            expires_at=value.get("expires_at"),
            active=value.get("active", True),
        )


def transition_assessment_status(current: str, requested: str) -> str:
    """Apply the explicit assessment lifecycle graph and fail closed."""
    current = _required_text(current, "current status")
    requested = _required_text(requested, "requested status")
    if current not in _LIFECYCLE_TRANSITIONS:
        raise ValueError("unknown current assessment status")
    if requested not in _LIFECYCLE_TRANSITIONS:
        raise ValueError("unknown requested assessment status")
    if requested not in _LIFECYCLE_TRANSITIONS[current]:
        raise ValueError(f"assessment transition {current!r}->{requested!r} is not allowed")
    return requested


@dataclass(frozen=True)
class AssessmentExecutionRequest:
    """A bounded request to execute one assessment-owned scanner operation."""

    request_id: str
    organization_id: str
    assessment_id: str
    principal_id: str
    target: str
    tool_id: str
    assessment_status: str
    membership_role: str
    approved: bool
    created_at: float
    external_identity: ExternalIdentityAssertion | None = None
    schema_version: str = REQUEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for value, label in (
            (self.request_id, "request id"),
            (self.organization_id, "organization id"),
            (self.assessment_id, "assessment id"),
            (self.principal_id, "principal id"),
            (self.tool_id, "tool id"),
        ):
            _required_text(value, label)
        canonical, kind = normalize_target(self.target)
        if kind not in {"host", "ip", "url"}:
            raise ValueError("execution target must be a canonical host, IP, or URL")
        object.__setattr__(self, "target", canonical)
        _required_text(self.assessment_status, "assessment status")
        _required_text(self.membership_role, "membership role")
        if self.membership_role not in _EXECUTION_ROLES:
            raise PermissionError("membership role cannot execute assessment work")
        if not isinstance(self.approved, bool) or not self.approved:
            raise PermissionError("assessment execution requires explicit approval")
        _finite_timestamp(self.created_at, "created_at")
        if self.external_identity is not None and (
            self.external_identity.organization_id != self.organization_id
            or self.external_identity.subject != self.principal_id
        ):
            raise PermissionError("external identity is not bound to this request")

    def validate(
        self,
        *,
        scope_checker: Callable[[str], object],
        now: float | None = None,
        max_age_s: float = 300.0,
    ) -> None:
        if self.assessment_status != "active":
            raise PermissionError("assessment must be active before execution")
        current = time.time() if now is None else _finite_timestamp(now, "now")
        if current - self.created_at > max_age_s:
            raise PermissionError("assessment execution request is stale")
        if current + 30 < self.created_at:
            raise PermissionError("assessment execution request is from the future")
        decision = scope_checker(self.target)
        allowed = decision if isinstance(decision, bool) else getattr(decision, "allowed", False)
        if allowed is not True:
            raise PermissionError("assessment target is outside the current scope")


@dataclass(frozen=True)
class BbotExecutionResult:
    request_id: str
    exit_code: int
    findings: tuple[object, ...]
    raw_output: str


class BbotExecutionBoundary:
    """Approved, scope-checked BBOT process boundary.

    This is deliberately separate from the parser: callers must provide a
    current assessment request, and the command is validated before spawn.
    """

    def __init__(
        self,
        governor,
        *,
        scope_checker: Callable[[str], object],
        binary: str = "bbot",
        timeout_s: float = 300.0,
        max_output_bytes: int = 8 * 1024 * 1024,
    ) -> None:
        self.governor = governor
        self.scope_checker = scope_checker
        self.binary = _required_text(binary, "BBOT binary")
        if timeout_s <= 0 or timeout_s > 3600:
            raise ValueError("timeout_s must be between 0 and 3600")
        if max_output_bytes < 1024 or max_output_bytes > 128 * 1024 * 1024:
            raise ValueError("max_output_bytes is outside the supported bound")
        self.timeout_s = float(timeout_s)
        self.max_output_bytes = int(max_output_bytes)

    def prepare(self, request: AssessmentExecutionRequest) -> tuple[str, ...]:
        if request.tool_id != "bbot":
            raise ValueError("assessment request is not a BBOT request")
        request.validate(scope_checker=self.scope_checker)
        argv = (self.binary, "-t", request.target, "-f", "json")
        self.governor.validate_argv(argv)
        return argv

    async def execute(self, request: AssessmentExecutionRequest) -> BbotExecutionResult:
        argv = self.prepare(request)
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=(os.name == "posix"),
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=self.timeout_s)
        except asyncio.TimeoutError:
            if os.name == "posix" and process.pid:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            await process.wait()
            raise TimeoutError("BBOT execution timed out") from None
        if len(stdout) > self.max_output_bytes:
            raise ValueError("BBOT output exceeded the configured bound")
        raw = stdout.decode("utf-8", errors="replace")
        findings = tuple(parse_bbot_jsonl(raw.splitlines()))
        return BbotExecutionResult(
            request_id=request.request_id,
            exit_code=int(process.returncode or 0),
            findings=findings,
            raw_output=raw,
        )
