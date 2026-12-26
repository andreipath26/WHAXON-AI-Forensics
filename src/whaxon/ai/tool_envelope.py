"""Structured tool-result envelopes (A046, A047) and context-aware tool selection (A048)."""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_PHASE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "recon": ("recon", "discovery", "dns", "osint"),
    "enumeration": ("enum", "enumeration", "web", "service", "http"),
    "vulnerability": ("vuln", "vulnerability", "scanner", "sqli", "xss"),
    "initial-access": ("exploit", "auth", "credential"),
    "post-access": ("session", "enum", "credential"),
    "lateral": ("session", "network", "pivot"),
}


@dataclass(frozen=True)
class ToolResultEnvelope:
    tool_id: str
    summary: str
    finding_count: int
    inline_excerpt: str
    artifact_ref: str | None
    artifact_sha256: str | None
    truncated: bool


def externalize_tool_output(
    tool_id: str,
    raw_output: str,
    *,
    artifact_dir: str | Path,
    finding_count: int = 0,
    inline_limit: int = 1024,
) -> ToolResultEnvelope:
    """Store large tool outputs externally and return a compact envelope (A046, A047)."""
    text = raw_output or ""
    if len(text) <= inline_limit:
        return ToolResultEnvelope(
            tool_id=tool_id,
            summary=f"{tool_id}: {finding_count} finding(s), {len(text)} chars",
            finding_count=finding_count,
            inline_excerpt=text,
            artifact_ref=None,
            artifact_sha256=None,
            truncated=False,
        )

    dest_dir = Path(artifact_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    artifact_path = dest_dir / f"{tool_id}_{digest[:16]}.txt"
    artifact_path.write_text(text, encoding="utf-8")

    return ToolResultEnvelope(
        tool_id=tool_id,
        summary=f"{tool_id}: {finding_count} finding(s), {len(text)} chars (externalized)",
        finding_count=finding_count,
        inline_excerpt=text[:inline_limit],
        artifact_ref=str(artifact_path),
        artifact_sha256=digest,
        truncated=True,
    )


def select_tools_for_phase(
    catalog: Sequence[Mapping[str, Any]],
    *,
    phase: str,
    max_tools: int = 15,
) -> list[dict[str, Any]]:
    """Select relevant catalog entries for the active assessment phase (A048)."""
    preferred = _PHASE_CATEGORIES.get(phase.strip().lower(), ())
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for item in catalog:
        cat = str(item.get("category", "")).strip().lower()
        tid = str(item.get("id", ""))
        rank = 0 if any(p in cat for p in preferred) else 1
        scored.append((rank, tid, dict(item)))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [entry for _, _, entry in scored[: max(0, max_tools)]]
