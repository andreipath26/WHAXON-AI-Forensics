"""AI conversation workspace service (A173)."""
from __future__ import annotations

from typing import Any

from .conversation_store import ConversationStore
from .operator_intervention import OperatorInterventionLog
from .workflow_questions import WorkflowQuestionQueue


def build_ai_conversation_workspace(
    *,
    session_id: str,
    mission_id: str,
    conversations: ConversationStore,
    questions: WorkflowQuestionQueue,
    interventions: OperatorInterventionLog,
) -> dict[str, Any]:
    """Assemble unified AI conversation workspace state for UI/API (A173)."""
    pending = [
        {
            "question_id": q.question_id,
            "task_id": q.task_id,
            "prompt": q.prompt,
            "status": q.status,
        }
        for q in questions._questions.values()
        if q.mission_id == mission_id and q.status == "pending"
    ]
    notes = [
        {"operator_id": n.operator_id, "note": n.note, "created_at": n.created_at}
        for n in interventions.for_mission(mission_id)
    ]
    return {
        "session_id": session_id,
        "mission_id": mission_id,
        "turns": conversations.recent_turns(session_id),
        "pending_questions": pending,
        "operator_notes": notes,
        "ai_grants_authority": False,
    }
