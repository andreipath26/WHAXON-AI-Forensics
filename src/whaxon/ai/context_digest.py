"""Context digest generation (A027): deterministic SHA-256-bound state summary."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def generate_context_digest(
    *,
    mission_id: str,
    phase: str,
    step: int,
    evidence_count: int,
    finding_count: int,
) -> dict[str, Any]:
    """Generate a compact, tamper-evident context digest for planner continuity."""
    payload = {
        "mission_id": mission_id,
        "phase": phase,
        "step": int(step),
        "evidence_count": int(evidence_count),
        "finding_count": int(finding_count),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        **payload,
        "digest_sha256": hashlib.sha256(canonical).hexdigest(),
    }
