"""Deterministic correlation of findings into evidence-backed attack paths."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from .evidence_state import Evidence, EvidenceState, EvidenceStateRecord, Provenance
from .finding_dedup import finding_fingerprint


def _target(finding: Mapping) -> str:
    data = finding.get("data") or {}
    value = data.get("target") or data.get("host") or data.get("url") or data.get("ip")
    if not value:
        return ""
    text = str(value)
    parsed = urlsplit(text)
    return (parsed.hostname or text.split(":", 1)[0]).lower()


def _ref(finding: Mapping, index: int) -> str:
    explicit = finding.get("finding_id") or finding.get("id") or finding.get("seq")
    if explicit is not None:
        return str(explicit)
    return f"finding:{finding_fingerprint(finding)}:{index}"


def _is_exposure(finding: Mapping) -> bool:
    kind = str(finding.get("kind", ""))
    data = finding.get("data") or {}
    return kind in {"open_port", "web_issue", "found_path", "service"} or (
        kind == "correlated" and data.get("pattern") in {
            "web_service", "exposed_service", "web_login_surface"
        }
    )


def _is_impact(finding: Mapping) -> bool:
    kind = str(finding.get("kind", ""))
    data = finding.get("data") or {}
    return kind in {"sqli", "sql_injection", "xss", "ssrf", "ntlm_hash"} or (
        kind == "correlated" and data.get("pattern") in {
            "web_vuln", "weak_credential", "vulnerable_service"
        }
    )


def _path_id(target: str, refs: tuple[str, ...]) -> str:
    digest = hashlib.sha256(json.dumps([target, refs], separators=(",", ":")).encode()).hexdigest()
    return f"attack-path:{digest[:24]}"


@dataclass(frozen=True, slots=True)
class AttackPath:
    """A correlated sequence of findings and its evidence state."""

    path_id: str
    target: str
    finding_refs: tuple[str, ...]
    relationship: str
    state: EvidenceStateRecord

    @property
    def evidence(self) -> tuple[Evidence, ...]:
        return self.state.evidence

    @property
    def provenance(self) -> tuple[Provenance, ...]:
        return self.state.provenance

    @property
    def status(self) -> str:
        """String form useful to stores and report serializers."""
        return self.state.state.value

    def to_dict(self) -> dict:
        return {
            "path_id": self.path_id,
            "target": self.target,
            "finding_refs": list(self.finding_refs),
            "relationship": self.relationship,
            "evidence_state": self.state.to_dict(),
        }


def correlate_attack_paths(findings: Iterable[Mapping]) -> list[AttackPath]:
    """Build stable two-step paths from exposure and impact findings.

    Correlation is conservative: findings must share a normalized target, and
    at least one side must be an exposure while the other is an impact.  Raw
    findings remain the evidence; the derived path is never treated as proof
    of exploitability by itself.
    """
    groups: dict[str, list[tuple[int, Mapping]]] = defaultdict(list)
    for index, finding in enumerate(findings):
        # Adapters produce Finding instances while the store returns dicts.
        # Normalize only at this boundary so neither representation has to
        # know about the other.
        if not isinstance(finding, Mapping) and hasattr(finding, "to_dict"):
            finding = finding.to_dict()
        if isinstance(finding, Mapping):
            target = _target(finding)
            if target:
                groups[target].append((index, finding))

    paths: list[AttackPath] = []
    for target, group in sorted(groups.items()):
        for left_pos, (left_index, left) in enumerate(group):
            for right_index, right in group[left_pos + 1:]:
                if not ((_is_exposure(left) and _is_impact(right)) or
                        (_is_impact(left) and _is_exposure(right))):
                    continue
                refs = (_ref(left, left_index), _ref(right, right_index))
                evidence = tuple(
                    Evidence(
                        evidence_id=f"{ref}:evidence",
                        kind="finding",
                        summary=str(item.get("raw_line") or item.get("kind") or "finding"),
                        finding_ref=ref,
                    )
                    for ref, item in zip(refs, (left, right), strict=True)
                )
                provenance = tuple(
                    Provenance(
                        source=str(item.get("source") or "unknown"),
                        source_id=ref,
                        rule="same-target-exposure-impact",
                    )
                    for ref, item in zip(refs, (left, right), strict=True)
                )
                state = EvidenceStateRecord(
                    state=EvidenceState.CANDIDATE,
                    evidence=evidence,
                    provenance=provenance,
                    reason="correlated exposure and impact observations; validation pending",
                )
                paths.append(AttackPath(
                    path_id=_path_id(target, refs),
                    target=target,
                    finding_refs=refs,
                    relationship="exposure-to-impact",
                    state=state,
                ))
    return paths


# Short alias for callers that already use the correlator terminology.
build_attack_paths = correlate_attack_paths
correlate_findings_to_attack_paths = correlate_attack_paths
