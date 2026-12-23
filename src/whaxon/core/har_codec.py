"""Bounded HAR 1.2 import and export (A096, A097) with credential redaction."""
from __future__ import annotations

import json
from typing import Any

from .redactor import redact_mapping

MAX_HAR_ENTRIES = 10_000


def export_har_document(entries: list[dict[str, Any]]) -> str:
    """Export redacted HTTP entries as a HAR 1.2 JSON string."""
    safe_entries = [redact_mapping(e) for e in entries[:MAX_HAR_ENTRIES]]
    doc = {
        "log": {
            "version": "1.2",
            "creator": {"name": "WHAXON", "version": "1.0.0"},
            "entries": safe_entries,
        }
    }
    return json.dumps(doc, sort_keys=True, separators=(",", ":"))


def parse_har_entries(raw_json: str) -> list[dict[str, Any]]:
    """Parse bounded HAR 1.2 JSON entries with credential redaction."""
    doc = json.loads(raw_json)
    log = doc.get("log") if isinstance(doc, dict) else None
    entries = log.get("entries") if isinstance(log, dict) else None
    if not isinstance(entries, list):
        raise ValueError("HAR document must contain log.entries list")
    if len(entries) > MAX_HAR_ENTRIES:
        raise ValueError("HAR entry count exceeds limit")
    return [redact_mapping(e) for e in entries if isinstance(e, dict)]
