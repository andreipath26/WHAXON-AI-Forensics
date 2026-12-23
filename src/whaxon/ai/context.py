"""Durable, bounded planner context for Engine V2 AI sessions.

This module contains only JSON-safe planning data.  Persistence is performed
by the Core bridge in mission metadata; the AI package never opens a store or
executes a provider.  Every observation is tied to a sealed evidence record
reference so a later proposal can distinguish evidence from model inference.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = "whaxon.ai-planner-context.v1"
MAX_OBSERVATIONS = 32
MAX_CITATIONS = 24


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _bounded(value: Any, limit: int = 3600) -> Any:
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(raw) <= limit:
        return value
    if isinstance(value, dict):
        out = dict(value)
        for key in ("findings", "citations", "summary", "rationale"):
            if key in out:
                out[key] = [] if key in ("findings", "citations") else str(out[key])[:240]
        return out
    return str(value)[:limit]


@dataclass
class PlannerContext:
    mission_id: str
    goal: str
    target: str
    phase: str = "recon"
    next_step: int = 1
    observations: list[dict[str, Any]] = field(default_factory=list)
    completed_capabilities: list[str] = field(default_factory=list)
    proposed_capabilities: list[str] = field(default_factory=list)
    replans: int = 0

    def add_observation(self, observation: dict[str, Any]) -> None:
        if not isinstance(observation, dict):
            return
        item = _bounded(dict(observation))
        if not isinstance(item, dict):
            return
        self.observations.append(item)
        self.observations = self.observations[-MAX_OBSERVATIONS:]
        capability = str(item.get("capability_id") or "").strip()
        if capability and capability not in self.completed_capabilities:
            self.completed_capabilities.append(capability)
        self.completed_capabilities = self.completed_capabilities[-MAX_OBSERVATIONS:]

    def citations(self) -> list[dict[str, str]]:
        refs: dict[tuple[str, str, str], dict[str, str]] = {}
        for observation in self.observations:
            for ref in observation.get("citations") or []:
                if not isinstance(ref, dict):
                    continue
                if set(ref) != {"record_type", "record_id", "record_digest"}:
                    continue
                key = (str(ref["record_type"]), str(ref["record_id"]),
                       str(ref["record_digest"]))
                refs[key] = {k: str(v) for k, v in ref.items()}
        return list(refs.values())[-MAX_CITATIONS:]

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "mission_id": self.mission_id,
            "goal": self.goal,
            "target": self.target,
            "phase": self.phase,
            "next_step": int(self.next_step),
            "observations": self.observations[-MAX_OBSERVATIONS:],
            "completed_capabilities": self.completed_capabilities[-MAX_OBSERVATIONS:],
            "proposed_capabilities": self.proposed_capabilities[-MAX_OBSERVATIONS:],
            "replans": int(self.replans),
        }
        payload["context_digest"] = _digest(payload)
        return payload

    @classmethod
    def from_dict(cls, value: dict[str, Any], *, mission_id: str,
                  goal: str, target: str, phase: str = "recon") -> "PlannerContext":
        if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
            return cls(mission_id=mission_id, goal=goal, target=target, phase=phase)
        return cls(
            mission_id=mission_id, goal=goal, target=target,
            phase=str(value.get("phase") or phase),
            next_step=max(1, int(value.get("next_step") or 1)),
            observations=[x for x in value.get("observations", []) if isinstance(x, dict)][-MAX_OBSERVATIONS:],
            completed_capabilities=[str(x) for x in value.get("completed_capabilities", [])][-MAX_OBSERVATIONS:],
            proposed_capabilities=[str(x) for x in value.get("proposed_capabilities", [])][-MAX_OBSERVATIONS:],
            replans=max(0, int(value.get("replans") or 0)),
        )

    def planner_payload(self) -> dict[str, Any]:
        """Return bounded context safe to disclose to a planner provider."""
        return {
            "schema_version": SCHEMA_VERSION,
            "phase": self.phase,
            "next_step": self.next_step,
            "completed_capabilities": self.completed_capabilities[-16:],
            "observations": self.observations[-12:],
            "evidence_citations": self.citations(),
            "context_digest": self.to_dict()["context_digest"],
        }
