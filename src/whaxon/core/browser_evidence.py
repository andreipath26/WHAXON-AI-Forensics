"""Browser-generated assessment evidence packager (A110) with redaction and SHA-256."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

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
    redacted_dom = _TOKEN_RE.sub(r"\1[REDACTED]", (dom_html or "")[:max_dom_chars])
    cleaned_errors = tuple(_TOKEN_RE.sub(r"\1[REDACTED]", err[:500]) for err in console_errors)
    shot_sha = hashlib.sha256(screenshot_bytes).hexdigest()
    canonical = json.dumps(
        {
            "session_id": session_id,
            "url": url,
            "dom": redacted_dom,
            "console_errors": list(cleaned_errors),
            "screenshot_sha256": shot_sha,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return BrowserEvidencePackage(
        session_id=session_id,
        url=url,
        redacted_dom_excerpt=redacted_dom,
        console_errors=cleaned_errors,
        screenshot_sha256=shot_sha,
        package_sha256=hashlib.sha256(canonical).hexdigest(),
    )
