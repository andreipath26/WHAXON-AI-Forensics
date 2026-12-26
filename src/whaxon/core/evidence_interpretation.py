"""Evidence interpretation skills (A155) for raw scanner/probe observations."""
from __future__ import annotations

_INTERPRETATION_GUIDES: dict[str, tuple[str, ...]] = {
    "sqli": (
        "Confirm database error or time-delta baseline vs control probe.",
        "Verify parameter identity and HTTP status parity.",
    ),
    "xss": (
        "Verify unescaped reflection context (HTML body, attribute, or JS string).",
        "Confirm Content-Type is renderable HTML/SVG, not application/json.",
    ),
    "ssrf": (
        "Confirm out-of-band or target-controlled response delta.",
        "Rule out static cached responses or open-redirect-only behavior.",
    ),
    "open_port": (
        "Verify service banner/handshake rather than SYN/ACK alone.",
    ),
}


def interpretation_checklist(finding_kind: str) -> tuple[str, ...]:
    """Return advisory interpretation steps for a finding kind (A155)."""
    return _INTERPRETATION_GUIDES.get(
        finding_kind.strip().lower(),
        ("Verify raw request/response or command output before accepting.",),
    )
