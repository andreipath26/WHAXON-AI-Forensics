"""Immutable finding lifecycle history (A140)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

FINDING_STATES = frozenset({
    "candidate",
    "verified",
    "false_positive",
    "retest_pending",
    "fixed",
    "still_vulnerable",
    "inconclusive",
})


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

    def history_for(self, finding_id: str) -> list[FindingLifecycleEvent]:
        return list(self._events.get(finding_id, ()))
