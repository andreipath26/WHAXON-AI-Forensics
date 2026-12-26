"""Versioned assessment goal ledger (A005) with ownership and evidence links."""
from __future__ import annotations

from dataclasses import dataclass, field

GOAL_STATES = frozenset({"open", "in_progress", "achieved", "blocked", "abandoned"})


class GoalLedgerError(ValueError):
    """Raised when a goal ledger transition violates ownership or evidence rules."""


@dataclass
class GoalRecord:
    goal_id: str
    objective: str
    owner: str
    status: str = "open"
    revision: int = 1
    evidence_refs: list[str] = field(default_factory=list)


@dataclass
class GoalLedger:
    """Tracks assessment objectives with explicit ownership, revisions, and evidence."""

    _goals: dict[str, GoalRecord] = field(default_factory=dict)

    def create(self, *, goal_id: str, objective: str, owner: str) -> GoalRecord:
        if not goal_id.strip() or not objective.strip() or not owner.strip():
            raise GoalLedgerError("goal_id, objective, and owner are required")
        if goal_id in self._goals:
            raise GoalLedgerError(f"duplicate goal_id: {goal_id}")
        rec = GoalRecord(goal_id=goal_id, objective=objective.strip(), owner=owner.strip())
        self._goals[goal_id] = rec
        return rec

    def update_status(
        self,
        goal_id: str,
        *,
        status: str,
        evidence_ref: str = "",
    ) -> GoalRecord:
        rec = self._goals.get(goal_id)
        if rec is None:
            raise GoalLedgerError(f"unknown goal_id: {goal_id}")
        if status not in GOAL_STATES:
            raise GoalLedgerError(f"invalid goal status: {status!r}")
        if status == "achieved" and not evidence_ref.strip() and not rec.evidence_refs:
            raise GoalLedgerError("achieved goal requires at least one evidence_ref")
        if evidence_ref.strip() and evidence_ref not in rec.evidence_refs:
            rec.evidence_refs.append(evidence_ref.strip())
        rec.status = status
        rec.revision += 1
        return rec

    def list_goals(self) -> list[GoalRecord]:
        return list(self._goals.values())
