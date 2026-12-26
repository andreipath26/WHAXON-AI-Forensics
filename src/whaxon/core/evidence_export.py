"""Evidence export packager (A103) with redaction and SHA-256 manifest."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .redactor import redact_mapping


def export_redacted_evidence_bundle(
    *,
    assessment_id: str,
    records: list[dict[str, Any]],
    output_path: str | Path,
) -> dict[str, Any]:
    """Write a redacted, SHA-256-sealed JSON evidence export bundle."""
    safe_records = [redact_mapping(r) for r in records]
    payload = {
        "schema_version": "whaxon.evidence-export.v1",
        "assessment_id": assessment_id,
        "record_count": len(safe_records),
        "records": safe_records,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    return {"path": str(out), "sha256": digest, "record_count": len(safe_records)}
