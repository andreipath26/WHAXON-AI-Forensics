"""Skill versioning, gap identification, third-party approval, and knowledge import (A152-A154, A159)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .security_knowledge import KnowledgeEntry, SkillDefinition, SkillRegistry

SKILL_APPROVAL_STATES = frozenset({"proposed", "reviewed", "approved", "deprecated"})


class SkillGovernanceError(ValueError):
    """Raised when skill governance or knowledge import validation fails."""


@dataclass
class GovernedSkillRecord:
    definition: SkillDefinition
    version: str
    status: str = "proposed"
    reviewer: str = ""
    sha256: str = ""


@dataclass
class SkillGovernanceManager:
    """Manages skill versions, third-party review/approval, and gap identification."""

    registry: SkillRegistry = field(default_factory=SkillRegistry)
    _records: dict[str, GovernedSkillRecord] = field(default_factory=dict)

    def submit_skill(
        self,
        definition: SkillDefinition,
        *,
        version: str,
        sha256: str,
    ) -> GovernedSkillRecord:
        if not version.strip() or len(sha256.strip()) != 64:
            raise SkillGovernanceError("version and 64-char sha256 are required")
        rec = GovernedSkillRecord(
            definition=definition,
            version=version.strip(),
            status="proposed",
            sha256=sha256.strip(),
        )
        self._records[definition.skill_id.strip().lower()] = rec
        return rec

    def approve_skill(self, skill_id: str, *, reviewer: str) -> GovernedSkillRecord:
        if not reviewer.strip():
            raise SkillGovernanceError("reviewer identity is required for approval")
        rec = self._records.get(skill_id.strip().lower())
        if rec is None:
            raise SkillGovernanceError(f"unknown skill: {skill_id}")
        rec.status = "approved"
        rec.reviewer = reviewer.strip()
        self.registry.register(rec.definition)
        return rec

    def identify_gaps(self, required_categories: tuple[str, ...]) -> list[str]:
        """Return required skill categories with no approved skill in registry (A152)."""
        present = {s.category.lower() for s in self.registry._skills.values()}
        return [cat for cat in required_categories if cat.strip().lower() not in present]


def import_knowledge_package(raw_json: str, *, max_entries: int = 500) -> list[KnowledgeEntry]:
    """Validate and parse an external knowledge JSON package (A159)."""
    data: Any = json.loads(raw_json)
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise SkillGovernanceError("knowledge package must be a JSON object with 'entries' list")
    entries_raw = data["entries"]
    if len(entries_raw) > max_entries:
        raise SkillGovernanceError("knowledge package exceeds max_entries bound")
    out: list[KnowledgeEntry] = []
    for item in entries_raw:
        if not isinstance(item, dict):
            raise SkillGovernanceError("each knowledge entry must be an object")
        fw = str(item.get("framework", "")).strip().upper()
        eid = str(item.get("entry_id", "")).strip().upper()
        title = str(item.get("title", "")).strip()
        summary = str(item.get("summary", "")).strip()
        if fw not in {"MITRE_ATTACK", "CWE", "OWASP_WSTG"} or not eid or not title:
            raise SkillGovernanceError(f"invalid knowledge entry: {item!r}")
        out.append(KnowledgeEntry(framework=fw, entry_id=eid, title=title, summary=summary))
    return out
