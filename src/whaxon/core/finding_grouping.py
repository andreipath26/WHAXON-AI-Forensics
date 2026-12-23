"""Finding grouping (A136) by kind, severity, cwe, or target host."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from .findings import Finding


def group_findings(
    findings: Sequence[Finding],
    *,
    by: str = "severity",
) -> dict[str, list[Finding]]:
    """Group findings deterministically by 'severity', 'kind', 'cwe', or 'host'."""
    if by not in {"severity", "kind", "cwe", "host"}:
        raise ValueError(f"unsupported group_by key: {by!r}")
    grouped: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        if by == "severity":
            key = f.severity.lower() or "info"
        elif by == "kind":
            key = f.kind.lower() or "unknown"
        elif by == "cwe":
            key = f.cwe.upper() or "UNMAPPED"
        else:
            key = str(f.data.get("host") or f.data.get("target") or "unknown")
        grouped[key].append(f)
    return dict(sorted(grouped.items()))
