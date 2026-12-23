"""Remediation validation guidance (A158) before retest execution."""
from __future__ import annotations

_RETEST_GUIDANCE: dict[str, tuple[str, ...]] = {
    "sqli": ("Confirm parameterized queries or strict allowlists were deployed.", "Replay exact original request context."),
    "xss": ("Confirm context-aware output encoding and CSP headers.", "Verify payload no longer executes or reflects unescaped."),
    "ssrf": ("Confirm egress allowlist / metadata IP block.", "Replay original internal/loopback probe."),
}


def remediation_validation_steps(finding_kind: str) -> tuple[str, ...]:
    """Return pre-retest validation steps for a finding kind (A158)."""
    return _RETEST_GUIDANCE.get(
        finding_kind.strip().lower(),
        ("Confirm patch deployment on target.", "Replay original verified probe conservatively."),
    )
