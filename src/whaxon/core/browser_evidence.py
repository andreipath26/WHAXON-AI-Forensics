"""Browser-generated assessment evidence packager (A110) with redaction and SHA-256."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from .sensitive_redaction import redact_text, redact_url

_TOKEN_RE = re.compile(r"(?i)(bearer\s+|token=|password=|api_key=)[^\s&\"']+")


@dataclass(frozen=True)
class BrowserEvidencePackage:
    session_id: str
    url: str
    redacted_dom_excerpt: str
    console_errors: tuple[str, ...]
    screenshot_sha256: str
    package_sha256: str


def package_browser_evidence(
    *,
    session_id: str,
    url: str,
    dom_html: str,
    console_errors: tuple[str, ...] = (),
    screenshot_bytes: bytes = b"",
    max_dom_chars: int = 4000,
) -> BrowserEvidencePackage:
    """Create a redacted, SHA-256-sealed browser evidence package (A110)."""
    if not isinstance(session_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", session_id,
    ):
        raise ValueError("browser evidence session_id is malformed")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("browser evidence URL is required")
    if not isinstance(dom_html, str):
        raise TypeError("browser evidence DOM must be text")
    if isinstance(max_dom_chars, bool) or not isinstance(max_dom_chars, int) or not 1 <= max_dom_chars <= 1_000_000:
        raise ValueError("browser evidence DOM limit is out of bounds")
    if not isinstance(screenshot_bytes, bytes):
        raise TypeError("browser evidence screenshot must be bytes")
    safe_url = redact_url(url)
    redacted_dom = redact_text(_TOKEN_RE.sub(r"\1[REDACTED]", dom_html[:max_dom_chars]))
    cleaned_errors = tuple(
        redact_text(_TOKEN_RE.sub(r"\1[REDACTED]", str(err)[:500]))
        for err in console_errors
    )
    shot_sha = hashlib.sha256(screenshot_bytes).hexdigest()
    canonical = json.dumps(
        {
            "session_id": session_id,
            "url": safe_url,
            "dom": redacted_dom,
            "console_errors": list(cleaned_errors),
            "screenshot_sha256": shot_sha,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return BrowserEvidencePackage(
        session_id=session_id,
        url=safe_url,
        redacted_dom_excerpt=redacted_dom,
        console_errors=cleaned_errors,
        screenshot_sha256=shot_sha,
        package_sha256=hashlib.sha256(canonical).hexdigest(),
    )
