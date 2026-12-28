"""Finding remediation lifecycle, separate from dependency readiness planning.

This module describes work on an already-recorded security finding.  It has no
dependency-manifest or installer dependency and never executes a remediation.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .finding_lifecycle import FindingLifecycleHistory
from .retest_history import RetestAttempt

REMEDIATION_STATES = frozenset({
    "proposed", "accepted", "in_progress", "awaiting_retest", "blocked", "closed",
})
REMEDIATION_TRANSITIONS = {
    "proposed": frozenset({"accepted", "blocked"}),
    "accepted": frozenset({"in_progress", "blocked"}),
    "in_progress": frozenset({"awaiting_retest", "blocked"}),
    "awaiting_retest": frozenset({"closed", "in_progress", "blocked"}),
    "blocked": frozenset({"accepted", "in_progress"}),
    "closed": frozenset(),
}


@dataclass(frozen=True)
class FindingRemediation:
    """Reviewable remediation work item bound to one finding."""

    remediation_id: str
    finding_id: str
    action: str
    owner: str
    state: str = "proposed"
    retest_attempt_id: str | None = None
    updated_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        for value, name in ((self.remediation_id, "remediation_id"),
                            (self.finding_id, "finding_id"),
                            (self.action, "action"),
                            (self.owner, "owner")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if self.state not in REMEDIATION_STATES:
            raise ValueError(f"invalid remediation state: {self.state!r}")


@dataclass
class FindingRemediationWorkflow:
    """Append-only-ish in-memory workflow for finding remediation and retest."""

    _items: dict[str, FindingRemediation] = field(default_factory=dict)
    _events: dict[str, list[tuple[str, str, str, float]]] = field(default_factory=dict)

    def create(self, *, remediation_id: str, finding_id: str, action: str, owner: str) -> FindingRemediation:
        if remediation_id in self._items:
            raise ValueError("remediation_id already exists")
        item = FindingRemediation(remediation_id, finding_id, action.strip(), owner.strip())
        self._items[remediation_id] = item
        self._events[remediation_id] = []
        return item

    def get(self, remediation_id: str) -> FindingRemediation:
        try:
            return self._items[remediation_id]
        except KeyError as exc:
            raise KeyError(f"unknown remediation: {remediation_id}") from exc

    def transition(self, remediation_id: str, *, state: str, actor: str) -> FindingRemediation:
        item = self.get(remediation_id)
        if not actor.strip():
            raise ValueError("actor is required")
        if state not in REMEDIATION_STATES:
            raise ValueError(f"invalid remediation state: {state!r}")
        if state not in REMEDIATION_TRANSITIONS[item.state]:
            raise ValueError(f"invalid remediation transition: {item.state} -> {state}")
        updated = FindingRemediation(**{**item.__dict__, "state": state, "updated_at": time.time()})
        self._items[remediation_id] = updated
        self._events[remediation_id].append((item.state, state, actor.strip(), updated.updated_at))
        return updated

    def link_retest(
        self,
        remediation_id: str,
        attempt: RetestAttempt,
        *,
        finding_lifecycle: FindingLifecycleHistory | None = None,
        actor: str = "system",
    ) -> FindingRemediation:
        """Link a retest and advance remediation/finding state from its outcome."""
        item = self.get(remediation_id)
        if attempt.remediation_id != remediation_id or attempt.finding_id != item.finding_id:
            raise ValueError("retest is not linked to this remediation and finding")
        if item.state != "awaiting_retest":
            raise ValueError("retest linkage requires awaiting_retest remediation state")
        target = {"fixed": "closed", "still_vulnerable": "in_progress", "inconclusive": "blocked"}[attempt.outcome]
        updated = self.transition(remediation_id, state=target, actor=actor)
        if finding_lifecycle is not None:
            expected = {"fixed": "fixed", "still_vulnerable": "still_vulnerable", "inconclusive": "inconclusive"}[attempt.outcome]
            finding_lifecycle.transition(item.finding_id, to_state=expected, actor=actor, reason=attempt.reason)
        return updated

    def events_for(self, remediation_id: str) -> list[tuple[str, str, str, float]]:
        return list(self._events.get(remediation_id, ()))
