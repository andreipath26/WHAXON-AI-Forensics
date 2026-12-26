"""Read-only operator intervention (A028): advisory guidance without approval bypass."""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class OperatorInterventionNote:
    operator_id: str
    mission_id: str
    note: str
    created_at: float
    bypasses_approval: bool = False


@dataclass
class OperatorInterventionLog:
    """Records read-only operator guidance notes for planner context."""

    _notes: list[OperatorInterventionNote] = field(default_factory=list)

    def add_note(self, *, operator_id: str, mission_id: str, note: str) -> OperatorInterventionNote:
        if not operator_id.strip() or not mission_id.strip() or not note.strip():
            raise ValueError("operator_id, mission_id, and note are required")
        entry = OperatorInterventionNote(
            operator_id=operator_id.strip(),
            mission_id=mission_id.strip(),
            note=note.strip()[:1000],
            created_at=time.time(),
            bypasses_approval=False,
        )
        self._notes.append(entry)
        return entry

    def for_mission(self, mission_id: str) -> list[OperatorInterventionNote]:
        return [n for n in self._notes if n.mission_id == mission_id.strip()]
