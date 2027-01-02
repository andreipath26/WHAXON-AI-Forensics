"""Immutable finding lifecycle history (A140)."""
from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

FINDING_STATES = frozenset({
    # Evidence-state vocabulary.  The legacy values remain accepted so older
    # persisted histories can still be read without migration.
    "detected",
    "candidate",
    "validation-pending",
    "confirmed",
    "blocked",
    "verified",
    "false_positive",
    "retest_pending",
    "fixed",
    "still_vulnerable",
    "inconclusive",
})

# A finding may only move through the evidence-backed remediation loop.  Keeping
# this graph here (rather than in a dependency planner) makes the two lifecycles
# independent and prevents a dependency-readiness result from closing a finding.
FINDING_TRANSITIONS = {
    "detected": frozenset({"candidate", "validation-pending", "blocked"}),
    "candidate": frozenset({"validation-pending", "verified", "false_positive", "inconclusive"}),
    "validation-pending": frozenset({"confirmed", "inconclusive", "blocked", "candidate"}),
    "confirmed": frozenset({"retest_pending", "fixed", "still_vulnerable"}),
    "blocked": frozenset({"validation-pending", "candidate", "inconclusive"}),
    "verified": frozenset({"retest_pending", "false_positive", "confirmed"}),
    "false_positive": frozenset(),
    "retest_pending": frozenset({"fixed", "still_vulnerable", "inconclusive"}),
    "fixed": frozenset({"retest_pending"}),
    "still_vulnerable": frozenset({"retest_pending", "fixed"}),
    "inconclusive": frozenset({"retest_pending", "still_vulnerable", "fixed"}),
}


@dataclass(frozen=True)
class FindingLifecycleEvent:
    finding_id: str
    from_state: str
    to_state: str
    actor: str
    reason: str
    recorded_at: float


@dataclass
class FindingLifecycleHistory:
    """Append-only finding state transition history."""

    _events: dict[str, list[FindingLifecycleEvent]] = field(default_factory=dict)

    def current_state(self, finding_id: str, *, default: str = "candidate") -> str:
        """Return the last state, without inventing a transition for a new finding."""
        events = self._events.get(finding_id, ())
        return events[-1].to_state if events else default

    def record_transition(
        self,
        *,
        finding_id: str,
        from_state: str,
        to_state: str,
        actor: str,
        reason: str,
    ) -> FindingLifecycleEvent:
        if from_state not in FINDING_STATES or to_state not in FINDING_STATES:
            raise ValueError("invalid finding lifecycle state")
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise ValueError("finding_id is required")
        if not isinstance(actor, str) or not isinstance(reason, str):
            raise ValueError("actor and reason must be strings")
        if not reason.strip():
            raise ValueError("reason is required")
        if to_state not in FINDING_TRANSITIONS[from_state]:
            raise ValueError(f"invalid finding lifecycle transition: {from_state} -> {to_state}")
        current = self.current_state(finding_id, default=from_state)
        if current != from_state:
            raise ValueError(
                f"finding {finding_id!r} is in {current!r}, not {from_state!r}"
            )
        ev = FindingLifecycleEvent(
            finding_id=finding_id,
            from_state=from_state,
            to_state=to_state,
            actor=actor.strip() or "system",
            reason=reason.strip(),
            recorded_at=time.time(),
        )
        self._events.setdefault(finding_id, []).append(ev)
        return ev

    def transition(
        self, finding_id: str, *, to_state: str, actor: str, reason: str,
    ) -> FindingLifecycleEvent:
        """Advance a finding from its recorded state using the transition graph."""
        return self.record_transition(
            finding_id=finding_id,
            from_state=self.current_state(finding_id),
            to_state=to_state,
            actor=actor,
            reason=reason,
        )

    def history_for(self, finding_id: str) -> list[FindingLifecycleEvent]:
        return list(self._events.get(finding_id, ()))

    def to_dict(self) -> dict[str, Any]:
        """Return a versioned append-only lifecycle snapshot."""
        return {
            "schema_version": "whaxon.finding-lifecycle.v1",
            "events": [
                {
                    "finding_id": event.finding_id,
                    "from_state": event.from_state,
                    "to_state": event.to_state,
                    "actor": event.actor,
                    "reason": event.reason,
                    "recorded_at": event.recorded_at,
                }
                for events in self._events.values()
                for event in events
            ],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "FindingLifecycleHistory":
        """Restore lifecycle history and enforce transition continuity."""
        if not isinstance(payload, Mapping):
            raise ValueError("finding lifecycle snapshot must be an object")
        if payload.get("schema_version") != "whaxon.finding-lifecycle.v1":
            raise ValueError("unsupported finding lifecycle schema version")
        raw_events = payload.get("events")
        if not isinstance(raw_events, list):
            raise ValueError("finding lifecycle events must be a list")
        restored = cls()
        for raw in raw_events:
            if not isinstance(raw, Mapping):
                raise ValueError("finding lifecycle event must be an object")
            recorded_at = raw.get("recorded_at")
            if isinstance(recorded_at, bool) or not isinstance(recorded_at, (int, float)):
                raise ValueError("recorded_at must be numeric")
            try:
                finding_id = raw["finding_id"]
                from_state = raw["from_state"]
                to_state = raw["to_state"]
                actor = raw["actor"]
                reason = raw["reason"]
            except KeyError as exc:
                raise ValueError("finding lifecycle event is malformed") from exc
            if not all(isinstance(value, str) for value in (finding_id, from_state, to_state, actor, reason)):
                raise ValueError("finding lifecycle event fields must be strings")
            if not finding_id.strip() or not actor.strip() or not reason.strip():
                raise ValueError("finding lifecycle event identity and reason are required")
            current = restored.current_state(finding_id.strip(), default=from_state)
            if current != from_state:
                raise ValueError("finding lifecycle history has a discontinuous transition")
            if from_state not in FINDING_STATES or to_state not in FINDING_STATES or to_state not in FINDING_TRANSITIONS[from_state]:
                raise ValueError("invalid finding lifecycle transition")
            event = FindingLifecycleEvent(
                finding_id=finding_id.strip(), from_state=from_state,
                to_state=to_state, actor=actor.strip(), reason=reason.strip(),
                recorded_at=float(recorded_at),
            )
            restored._events.setdefault(event.finding_id, []).append(event)
        return restored
